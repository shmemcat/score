"""Private v1 remote account client following the Cards Game Service Standard."""

import errno
import http.client
import json
import logging
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from flask import current_app, has_request_context, request
from .account_contracts import AccountIdentity, AccountSession, AccountsUnavailable

logger = logging.getLogger(__name__)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_account_response(outbound, *, retry_safe):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    for attempt in range(3):
        try:
            with opener.open(outbound, timeout=2) as response:
                return response.read(262145)
        except (OSError, urllib.error.URLError, http.client.HTTPException) as error:
            reason = getattr(error, "reason", error)
            conflict = isinstance(reason, OSError) and reason.errno in {errno.EADDRINUSE, 10048}
            interrupted = isinstance(
                reason,
                (
                    ConnectionResetError,
                    ConnectionAbortedError,
                    BrokenPipeError,
                    http.client.IncompleteRead,
                ),
            )
            if attempt == 2 or not (conflict or (retry_safe and interrupted)):
                raise
            time.sleep(0.02 * (attempt + 1))


def validate_origin(url):
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise ValueError("Account service URL must be an HTTP(S) origin")
    return url.rstrip("/")


def decode_identity(value):
    if value is None:
        return None
    if (
        not isinstance(value, dict)
        or type(value.get("id")) is not int
        or not 0 < value["id"] < 2**63
        or not isinstance(value.get("username"), str)
        or len(value["username"]) > 64
        or not isinstance(value.get("profile_icon"), str)
        or len(value["profile_icon"]) > 64
        or type(value.get("email_verified")) is not bool
    ):
        raise ValueError("Malformed identity")
    return AccountIdentity(
        value["id"],
        value["username"],
        value["profile_icon"],
        value["email_verified"],
    )


def has_session_cookie():
    configured = current_app.config.get("CARDS_COOKIE_NAME")
    candidates = [configured] if configured else []
    candidates.extend(["__Secure-cards_session", "__Host-cards_session", "cards_session"])
    return any(bool(request.cookies.get(name)) for name in candidates if name)


class RemoteAccounts:
    remote = True

    def __init__(self, url, service, token):
        self.url = validate_origin(url)
        if not service or not isinstance(token, str) or len(token) < 32:
            raise ValueError("Remote accounts require a service ID and a strong private token")
        self.service = service
        self.token = token

    def _call(self, path, data, browser=False):
        headers = {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + self.token,
            "X-Cards-Service": self.service,
        }
        if browser and has_request_context():
            for name in ("Cookie", "Origin", "X-CSRF-Token"):
                value = request.headers.get(name)
                if value:
                    if len(value) > 16384:
                        raise AccountsUnavailable("Oversized browser metadata")
                    headers[name] = value
        outbound = urllib.request.Request(
            self.url + "/_internal/accounts/v1/" + path,
            data=json.dumps(data).encode(),
            headers=headers,
            method="POST",
        )
        try:
            raw = read_account_response(
                outbound, retry_safe=path in {"session", "profiles"}
            )
            if len(raw) > 262144:
                raise ValueError("Oversized account response")
            result = json.loads(raw)
            if (
                not isinstance(result, dict)
                or type(result.get("version")) is not int
                or result["version"] != 1
            ):
                raise ValueError("Unsupported account contract")
            return result
        except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException) as error:
            reason = getattr(error, "reason", error)
            logger.warning(
                "Shared account %s request failed: %s (status=%s, errno=%s)",
                path,
                type(reason).__name__,
                getattr(error, "code", None),
                getattr(reason, "errno", None),
            )
            raise AccountsUnavailable("Account validation could not complete") from error

    def _state(self):
        cache = request.environ.setdefault("cards.remote_accounts", {})
        if "session" not in cache:
            if not has_session_cookie():
                cache["session"] = dict(
                    version=1,
                    user=None,
                    session=None,
                    identity=None,
                    valid_origin=False,
                    valid_csrf=False,
                )
            else:
                try:
                    state = self._call("session", {}, browser=True)
                    if "user" not in state or "session" not in state:
                        raise ValueError("Incomplete session response")
                    state["identity"] = decode_identity(state.get("user"))
                    row = state.get("session")
                    if row is not None and (
                        not isinstance(row, dict)
                        or not isinstance(row.get("csrf_token"), str)
                        or len(row["csrf_token"]) > 128
                    ):
                        raise ValueError("Malformed session")
                    if (
                        type(state.get("valid_origin")) is not bool
                        or type(state.get("valid_csrf")) is not bool
                    ):
                        raise ValueError("Malformed account guards")
                    cache["session"] = state
                except ValueError as error:
                    raise AccountsUnavailable("Invalid account response") from error
        return cache["session"]

    def cookie_user(self):
        return self._state().get("identity")

    def session(self):
        value = self._state().get("session")
        return AccountSession(value["csrf_token"]) if value else None

    def valid_origin(self):
        return bool(self._state().get("valid_origin"))

    def valid_csrf(self):
        return bool(self._state().get("valid_csrf"))

    def public_profiles(self, user_ids):
        ids = sorted({int(uid) for uid in user_ids if isinstance(uid, int) and uid > 0})
        result = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            data = self._call("profiles", {"user_ids": chunk})
            profiles = data.get("profiles")
            if not isinstance(profiles, dict):
                raise AccountsUnavailable("Malformed profile lookup")
            for key, raw in profiles.items():
                identity = decode_identity(raw)
                if identity is not None:
                    result[int(key)] = identity
        return result

    def refresh(self):
        if has_request_context():
            request.environ.pop("cards.remote_accounts", None)
