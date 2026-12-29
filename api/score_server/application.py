"""Flask + Flask-SocketIO application for score.shmem.dev."""

import copy
import hashlib
import json
import os
import re
import threading
import time
import uuid
from collections import deque
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from flask import Flask, jsonify, request
from flask_socketio import ConnectionRefusedError, SocketIO, join_room, leave_room
from sqlalchemy.engine import make_url
from werkzeug.middleware.proxy_fix import ProxyFix
from wsproto.utilities import ProtocolError as WebSocketProtocolError

from . import engine
from .account_cleanup import register_cleanup
from .account_contracts import AccountsUnavailable, LocalNullAccounts
from .account_remote import RemoteAccounts
from .models import DeletedAccount, ScoreLobby, ScoreReceipt, ScoreResult, db
from .presets import PRESET_ORDER, PRESETS, list_presets
from .schema import schema_ready, upgrade
from .time_utils import utcnow

GUEST_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,90}$")
CODE_RE = re.compile(r"^\d{4}$")
COMPACTION_AGE = timedelta(hours=24)
CREATE_RATE_LIMIT = 5
CREATE_RATE_WINDOW_SEC = 60.0
MAX_OPEN_LOBBIES_PER_CALLER = 20
DEFAULT_MAX_SOCKET_CONNECTIONS = 96


def _default_sqlite_uri() -> str:
    local_dir = Path(__file__).resolve().parent.parent / ".local"
    local_dir.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{(local_dir / 'score.sqlite').as_posix()}"


def _bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _json_fingerprint(action_name: str, data: dict) -> str:
    canonical = json.dumps({"action": action_name, "data": data}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _receipt_action_key(principal: str, action_id: str) -> str:
    return hashlib.sha256(f"{principal}\x00{action_id}".encode("utf-8")).hexdigest()


def _allowed_origins_set(app: Flask) -> set[str]:
    allowed = set()
    for key in ("SCORE_PUBLIC_URL", "CARDS_PUBLIC_URL"):
        raw = (app.config.get(key) or "").strip().rstrip("/")
        if raw:
            p = urlsplit(raw)
            if p.scheme and p.netloc:
                allowed.add(f"{p.scheme}://{p.netloc}")
    extra = app.config.get("CORS_ORIGINS", "")
    if isinstance(extra, str):
        for item in extra.split(","):
            item = item.strip().rstrip("/")
            if item:
                allowed.add(item)
    elif isinstance(extra, (list, tuple, set)):
        for item in extra:
            if item:
                allowed.add(str(item).strip().rstrip("/"))

    public_host = urlsplit(
        (app.config.get("SCORE_PUBLIC_URL") or app.config.get("CARDS_PUBLIC_URL") or "").strip()
    ).hostname
    if not allowed or public_host in {"localhost", "127.0.0.1"}:
        allowed.update(
            f"http://{host}:{port}"
            for host in ("localhost", "127.0.0.1")
            for port in range(3000, 3020)
        )
    return allowed


def _allowed_origin(app: Flask) -> bool:
    origin = request.headers.get("Origin")
    if not origin:
        return True
    parsed_origin = urlsplit(origin)
    origin_norm = f"{parsed_origin.scheme}://{parsed_origin.netloc}"
    return origin_norm in _allowed_origins_set(app)


def create_app(config=None, *, accounts=None):
    app = Flask("score_server")
    app.config.from_mapping(
        SQLALCHEMY_DATABASE_URI=os.environ.get("SCORE_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or _default_sqlite_uri(),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        MAX_CONTENT_LENGTH=64 * 1024,
        TRUSTED_PROXY_HOPS=int(os.environ.get("TRUSTED_PROXY_HOPS", "0")),
        SCORE_PUBLIC_URL=os.environ.get("SCORE_PUBLIC_URL", "http://localhost:3006"),
        CARDS_PUBLIC_URL=os.environ.get("CARDS_PUBLIC_URL", "http://localhost:3000"),
        CORS_ORIGINS=os.environ.get("CORS_ORIGINS", ""),
        CARDS_COOKIE_NAME=os.environ.get("CARDS_COOKIE_NAME", ""),
        CARDS_ACCOUNTS_URL=os.environ.get("CARDS_ACCOUNTS_URL", ""),
        CARDS_SERVICE_ID=os.environ.get("CARDS_SERVICE_ID", "score-game"),
        CARDS_SERVICE_TOKEN=os.environ.get("CARDS_SERVICE_TOKEN", ""),
        CARDS_ACCOUNTS_TOKEN=os.environ.get("CARDS_ACCOUNTS_TOKEN", ""),
        GAME_ACCOUNT_TOKENS=json.loads(
            os.environ.get("CARDS_GAME_ACCOUNT_TOKENS")
            or os.environ.get("GAME_ACCOUNT_TOKENS")
            or "{}"
        ),
        REQUIRE_ACCOUNTS=_bool_env("SCORE_REQUIRE_ACCOUNTS", False),
        AUTO_CREATE_SCHEMA=_bool_env("SCORE_AUTO_CREATE_SCHEMA", True),
        COMPONENT_VERSION=os.environ.get("SCORE_SERVER_VERSION", "development"),
        SOURCE_REVISION=os.environ.get("SCORE_SOURCE_REVISION", "unknown"),
        ENABLE_COMPACTION=_bool_env("SCORE_ENABLE_COMPACTION", True),
        MAX_SOCKET_CONNECTIONS=max(
            1,
            int(os.environ.get("SCORE_MAX_SOCKET_CONNECTIONS", str(DEFAULT_MAX_SOCKET_CONNECTIONS))),
        ),
    )
    if config:
        app.config.update(config)

    uri = make_url(app.config["SQLALCHEMY_DATABASE_URI"])
    if uri.drivername == "postgresql":
        uri = uri.set(drivername="postgresql+psycopg2")
    app.config["SQLALCHEMY_DATABASE_URI"] = uri

    public = urlsplit((app.config.get("SCORE_PUBLIC_URL") or "").strip().rstrip("/"))
    app.config["CARDS_COOKIE_SECURE"] = public.scheme == "https"

    hops = int(app.config["TRUSTED_PROXY_HOPS"])
    if hops:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops)

    accounts_token = app.config["CARDS_SERVICE_TOKEN"] or app.config["CARDS_ACCOUNTS_TOKEN"]
    if accounts is not None:
        account_adapter = accounts
    elif app.config["CARDS_ACCOUNTS_URL"] and accounts_token:
        account_adapter = RemoteAccounts(
            app.config["CARDS_ACCOUNTS_URL"],
            app.config["CARDS_SERVICE_ID"] or "score-game",
            accounts_token,
        )
    elif app.config["REQUIRE_ACCOUNTS"]:
        raise ValueError("SCORE_REQUIRE_ACCOUNTS=1 requires CARDS_ACCOUNTS_URL and CARDS_SERVICE_TOKEN")
    else:
        account_adapter = LocalNullAccounts()

    app.extensions["accounts"] = account_adapter
    db.init_app(app)

    if app.config["AUTO_CREATE_SCHEMA"]:
        with app.app_context():
            upgrade()

    socketio = SocketIO(
        app,
        path="/score/socket.io",
        async_mode="threading",
        namespaces=["/score"],
        cors_allowed_origins=sorted(_allowed_origins_set(app)),
        logger=False,
        engineio_logger=False,
    )
    app.extensions["socketio"] = socketio

    room_lock = threading.RLock()
    app.extensions["room_lock"] = room_lock
    eio_lock = threading.Lock()
    pending_eio_handshakes: set[object] = set()
    eio_handshake_local = threading.local()
    create_buckets: dict[str, deque[float]] = {}
    active_sids: set[str] = set()
    app.extensions["active_sids"] = active_sids
    sid_principals: dict[str, str] = {}
    stop_compaction = threading.Event()
    app.extensions["score.stop_compaction"] = stop_compaction

    eio = socketio.server.eio

    def _prune_closed_eio_sockets() -> int:
        open_count = 0
        for existing_sid, sock in list(eio.sockets.items()):
            if getattr(sock, "closed", False):
                eio.sockets.pop(existing_sid, None)
            else:
                open_count += 1
        return open_count

    def _eio_has_connected_namespace(
        eio_sid: str, *, exclude_pre_connect_ns: str | None = None
    ) -> bool:
        manager = socketio.server.manager
        for ns in list(manager.get_namespaces()):
            ns_sid = manager.sid_from_eio_sid(eio_sid, ns)
            if ns_sid is None:
                continue
            if manager.is_connected(ns_sid, ns):
                return True
            if ns != exclude_pre_connect_ns and manager.is_pre_connected(ns_sid, ns):
                return True
        return False

    def _close_eio_session(eio_sid: str) -> None:
        if not eio_sid:
            return
        with eio_lock:
            sock = eio.sockets.pop(eio_sid, None)
        if sock is not None:
            try:
                sock.close(wait=False, reason=eio.reason.SERVER_DISCONNECT)
            except Exception:
                pass
        socketio.server.environ.pop(eio_sid, None)

    original_eio_connect = socketio.server._handle_eio_connect

    def _wrapped_eio_connect(eio_sid, environ):
        token = getattr(eio_handshake_local, "token", None)
        if token is not None:
            with eio_lock:
                pending_eio_handshakes.discard(token)
            eio_handshake_local.token = None
            eio_handshake_local.eio_sid = eio_sid
        return original_eio_connect(eio_sid, environ)

    eio.on("connect", _wrapped_eio_connect)

    original_eio_disconnect = socketio.server._handle_eio_disconnect

    def _wrapped_eio_disconnect(eio_sid, reason):
        try:
            return original_eio_disconnect(eio_sid, reason)
        finally:
            with eio_lock:
                eio.sockets.pop(eio_sid, None)

    eio.on("disconnect", _wrapped_eio_disconnect)

    def _bad_websocket_request(message: str = "Invalid websocket upgrade"):
        bad = eio._bad_request(message)
        bad["headers"] = [
            *bad["headers"],
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        return bad

    def _has_websocket_upgrade_headers(environ) -> bool:
        upgrade = (environ.get("HTTP_UPGRADE") or "").strip().lower()
        connections = [
            part.strip().lower()
            for part in (environ.get("HTTP_CONNECTION") or "").split(",")
        ]
        return upgrade == "websocket" and "upgrade" in connections

    original_eio_handle_connect = eio._handle_connect

    def _capped_eio_handle_connect(environ, start_response, transport):
        if transport == "websocket" and not _has_websocket_upgrade_headers(environ):
            return _bad_websocket_request()
        token = object()
        with eio_lock:
            max_sockets = max(1, int(app.config["MAX_SOCKET_CONNECTIONS"]))
            if _prune_closed_eio_sockets() + len(pending_eio_handshakes) >= max_sockets:
                return {
                    "status": "503 SERVICE UNAVAILABLE",
                    "headers": [
                        ("Content-Type", "application/json"),
                        ("Cache-Control", "no-store"),
                    ],
                    "response": json.dumps(
                        {
                            "error": "Too many active real-time connections.",
                            "code": "MAX_SOCKET_CONNECTIONS",
                        }
                    ).encode("utf-8"),
                }
            pending_eio_handshakes.add(token)
            eio_handshake_local.token = token
            eio_handshake_local.eio_sid = None
        failed = False
        try:
            return original_eio_handle_connect(environ, start_response, transport)
        except WebSocketProtocolError:
            failed = True
            if transport == "websocket":
                return _bad_websocket_request()
            raise
        except BaseException:
            failed = True
            raise
        finally:
            eio_sid = getattr(eio_handshake_local, "eio_sid", None)
            eio_handshake_local.eio_sid = None
            with eio_lock:
                pending_eio_handshakes.discard(token)
            if getattr(eio_handshake_local, "token", None) is token:
                eio_handshake_local.token = None
            if eio_sid is not None and (transport == "websocket" or failed):
                with eio_lock:
                    still_present = (
                        eio_sid in eio.sockets
                        or eio_sid in socketio.server.environ
                    )
                if still_present:
                    _close_eio_session(eio_sid)

    eio._handle_connect = _capped_eio_handle_connect

    original_eio_handle_request = eio.handle_request

    def _wrapped_eio_handle_request(environ, start_response):
        started = False

        def _tracking_start_response(status, headers, exc_info=None):
            nonlocal started
            started = True
            if exc_info is None:
                return start_response(status, headers)
            return start_response(status, headers, exc_info)

        if environ.get("REQUEST_METHOD") == "GET":
            query = parse_qs(environ.get("QUERY_STRING", ""))
            transport = query.get("transport", ["polling"])[0]
            if transport == "websocket" and not _has_websocket_upgrade_headers(environ):
                bad = _bad_websocket_request()
                cors_headers = eio._cors_headers(environ)
                start_response(bad["status"], bad["headers"] + cors_headers)
                return [bad["response"]]

        try:
            return original_eio_handle_request(environ, _tracking_start_response)
        except WebSocketProtocolError:
            if started:
                raise
            bad = _bad_websocket_request()
            cors_headers = eio._cors_headers(environ)
            start_response(bad["status"], bad["headers"] + cors_headers)
            return [bad["response"]]

    eio.handle_request = _wrapped_eio_handle_request

    original_sio_handle_connect = socketio.server._handle_connect

    def _wrapped_sio_handle_connect(eio_sid, namespace, data):
        if eio_sid not in socketio.server.environ:
            return
        target_ns = namespace or "/"
        try:
            return original_sio_handle_connect(eio_sid, namespace, data)
        finally:
            if not _eio_has_connected_namespace(
                eio_sid, exclude_pre_connect_ns=target_ns
            ):
                _close_eio_session(eio_sid)

    socketio.server._handle_connect = _wrapped_sio_handle_connect

    def get_accounts():
        return app.extensions["accounts"]

    def guest_token() -> str | None:
        token = (request.headers.get("X-Score-Guest-Token") or "").strip()
        if token and GUEST_TOKEN_RE.match(token):
            return token
        return None

    def resolve_caller(*, require_csrf: bool = False):
        """Resolve signed-in account (outside room lock) or guest token."""
        adapter = get_accounts()
        identity = adapter.cookie_user()
        if identity is not None:
            if not identity.email_verified:
                return None, None, ("Please verify your email address on Cards first.", 403, "EMAIL_UNVERIFIED")
            if require_csrf and not adapter.valid_csrf():
                return None, None, ("Invalid or expired session token. Please refresh.", 403, "CSRF_INVALID")
            with room_lock:
                if db.session.get(DeletedAccount, identity.id) is not None:
                    return None, None, ("Account has been deleted.", 403, "ACCOUNT_DELETED")
            return f"account:{identity.id}", identity, None

        if require_csrf and not _allowed_origin(app):
            return None, None, ("Origin not allowed.", 403, "ORIGIN_INVALID")

        token = guest_token()
        if token:
            return f"guest:{token}", None, None
        return None, None, None

    def announce(lobby_id: str, code: str, revision: int):
        socketio.emit(
            "lobby_updated",
            {"lobbyId": lobby_id, "code": code, "revision": revision},
            room=f"lobby:{lobby_id}",
            namespace="/score",
        )

    def disconnect_principal(principal: str):
        with room_lock:
            sids = [sid for sid, p in sid_principals.items() if p == principal]
        for sid in sids:
            eio_sid = socketio.server.manager.eio_sid_from_sid(sid, "/score")
            try:
                socketio.server.disconnect(sid, namespace="/score")
            except Exception:
                pass
            finally:
                with room_lock:
                    active_sids.discard(sid)
                    sid_principals.pop(sid, None)
            if eio_sid and not _eio_has_connected_namespace(eio_sid):
                _close_eio_session(eio_sid)

    register_cleanup(app, room_lock, announce, disconnect_principal)

    @app.after_request
    def security_headers(response):
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.errorhandler(AccountsUnavailable)
    def handle_accounts_unavailable(_err):
        return (
            jsonify(
                error="Accounts service is temporarily unavailable. Please try again.",
                code="ACCOUNTS_UNAVAILABLE",
            ),
            503,
        )

    def check_create_rate_limit(caller_key: str) -> str | None:
        now = time.monotonic()
        bucket = create_buckets.setdefault(caller_key, deque())
        while bucket and now - bucket[0] > CREATE_RATE_WINDOW_SEC:
            bucket.popleft()
        if len(bucket) >= CREATE_RATE_LIMIT:
            return "You're creating lobbies too quickly. Please wait a moment."
        bucket.append(now)
        return None

    def _active_lobby_count_for(caller_key: str) -> int:
        count = 0
        for row in ScoreLobby.query.filter_by(status="active").all():
            if engine.find_member_by_key(row.payload, caller_key) is not None:
                count += 1
        return count

    def _find_lobby_by_ref(ref: str) -> ScoreLobby | None:
        cleaned = (ref or "").strip()
        if CODE_RE.match(cleaned):
            active = (
                ScoreLobby.query.filter_by(code=cleaned, status="active")
                .order_by(ScoreLobby.updated_at.desc())
                .first()
            )
            if active is not None:
                return active
            return (
                ScoreLobby.query.filter_by(code=cleaned)
                .order_by(ScoreLobby.updated_at.desc())
                .first()
            )
        return db.session.get(ScoreLobby, cleaned)

    def _check_idempotency(
        lobby_id: str,
        principal: str,
        action_id: str | None,
        fingerprint: str,
    ):
        if not action_id:
            return None
        action_key = _receipt_action_key(principal, action_id)
        receipt = db.session.get(ScoreReceipt, (lobby_id, action_key))
        if receipt is None:
            return None
        if receipt.principal != principal or receipt.fingerprint != fingerprint:
            return (
                jsonify(error="Conflicting retry for the same action ID.", code="ACTION_CONFLICT"),
                409,
            )
        return jsonify(receipt.response), receipt.status_code

    def _save_receipt(
        lobby_id: str,
        action_id: str | None,
        principal: str,
        fingerprint: str,
        status_code: int,
        response_body: dict,
    ):
        if not action_id:
            return
        db.session.add(
            ScoreReceipt(
                lobby_id=lobby_id,
                action_id=_receipt_action_key(principal, action_id),
                principal=principal,
                fingerprint=fingerprint,
                status_code=status_code,
                response=response_body,
                created_at=utcnow(),
            )
        )

    @app.get("/health")
    def health():
        return jsonify(
            status="ok",
            component="score-game",
            version=app.config["COMPONENT_VERSION"],
            revision=app.config["SOURCE_REVISION"],
        )

    @app.get("/ready")
    def ready():
        configured = (
            not app.config["REQUIRE_ACCOUNTS"]
            or (
                bool(app.config["CARDS_ACCOUNTS_URL"])
                and bool(app.config["CARDS_SERVICE_TOKEN"] or app.config["CARDS_ACCOUNTS_TOKEN"])
            )
        )
        ok = configured and schema_ready()
        return jsonify(status="ready" if ok else "not-ready", component="score-game"), (
            200 if ok else 503
        )

    @app.get("/api/score/presets")
    def get_presets():
        return jsonify(presets=list_presets())

    @app.get("/api/score/lobbies/open")
    def list_open_lobbies():
        caller_key, _identity, err = resolve_caller()
        if err:
            return jsonify(error=err[0], code=err[2]), err[1]
        if not caller_key:
            return jsonify(lobbies=[])
        with room_lock:
            rows = (
                ScoreLobby.query.filter_by(status="active")
                .order_by(ScoreLobby.updated_at.desc())
                .all()
            )
            summaries = [
                engine.project_open_summary(row.payload, caller_key)
                for row in rows
                if engine.find_member_by_key(row.payload, caller_key) is not None
            ]
        return jsonify(lobbies=summaries)

    @app.post("/api/score/lobbies")
    def create_lobby():
        caller_key, identity, err = resolve_caller(require_csrf=True)
        if err:
            return jsonify(error=err[0], code=err[2]), err[1]
        if not caller_key:
            return jsonify(error="Missing guest session token.", code="GUEST_TOKEN_REQUIRED"), 400

        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify(error="Invalid JSON payload."), 400

        preset_id = str(body.get("preset", "bespoke")).strip()
        creator_name = (
            identity.username
            if identity is not None
            else str(body.get("displayName") or "").strip()
        )
        creator_icon = identity.profile_icon if identity is not None else "user"
        creator_account_id = identity.id if identity is not None else None
        initial_players = body.get("players") if isinstance(body.get("players"), list) else []
        initial_teams = body.get("teams") if isinstance(body.get("teams"), list) else []

        with room_lock:
            rate_err = check_create_rate_limit(caller_key)
            if rate_err:
                return jsonify(error=rate_err, code="RATE_LIMITED"), 429
            if _active_lobby_count_for(caller_key) >= MAX_OPEN_LOBBIES_PER_CALLER:
                return (
                    jsonify(
                        error=f"You already have {MAX_OPEN_LOBBIES_PER_CALLER} open lobbies. Finish or leave one first.",
                        code="MAX_OPEN_LOBBIES",
                    ),
                    400,
                )

            active_codes = {
                row.code
                for row in ScoreLobby.query.filter_by(status="active")
                .with_entities(ScoreLobby.code)
                .all()
            }
            lobby_id = str(uuid.uuid4())
            try:
                code = engine.generate_code(active_codes)
                payload = engine.create_lobby_state(
                    lobby_id=lobby_id,
                    code=code,
                    preset_id=preset_id,
                    config_input=body,
                    creator_key=caller_key,
                    creator_account_id=creator_account_id,
                    creator_name=creator_name,
                    creator_icon=creator_icon,
                    initial_players=initial_players,
                    initial_teams=initial_teams,
                )
            except ValueError as exc:
                return jsonify(error=str(exc)), 400

            now = utcnow()
            row = ScoreLobby(
                id=lobby_id,
                code=code,
                status="active",
                preset=payload["preset"],
                title=payload["title"],
                payload=payload,
                created_at=now,
                updated_at=now,
            )
            db.session.add(row)
            db.session.commit()
            projected = engine.project_lobby(payload, caller_key)

        return jsonify(lobby=projected), 201

    @app.get("/api/score/lobbies/<ref>")
    def get_lobby(ref):
        caller_key, _identity, err = resolve_caller()
        if err:
            return jsonify(error=err[0], code=err[2]), err[1]
        with room_lock:
            row = _find_lobby_by_ref(ref)
            if row is None:
                return jsonify(error="Scoresheet not found. Double-check the 4-digit code.", code="NOT_FOUND"), 404
            projected = engine.project_lobby(row.payload, caller_key)
        return jsonify(lobby=projected)

    def _mutate_lobby(ref: str, action_name: str, mutator):
        caller_key, identity, err = resolve_caller(require_csrf=True)
        if err:
            return jsonify(error=err[0], code=err[2]), err[1]
        if not caller_key:
            return jsonify(error="Missing guest session token.", code="GUEST_TOKEN_REQUIRED"), 400

        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify(error="Invalid JSON payload."), 400

        action_id = body.get("actionId")
        if action_id is not None and not isinstance(action_id, str):
            return jsonify(error="Invalid actionId."), 400
        expected_rev = body.get("expectedRevision")
        fingerprint = _json_fingerprint(action_name, {k: v for k, v in body.items() if k != "actionId"})

        broadcast = None
        with room_lock:
            row = _find_lobby_by_ref(ref)
            if row is None:
                return jsonify(error="Scoresheet not found.", code="NOT_FOUND"), 404

            replay = _check_idempotency(row.id, caller_key, action_id, fingerprint)
            if replay is not None:
                return replay

            data = copy.deepcopy(row.payload)
            if expected_rev is not None and expected_rev != data["revision"]:
                return (
                    jsonify(
                        error="Scoresheet was updated by someone else. Refreshing.",
                        code="STALE_REVISION",
                        lobby=engine.project_lobby(data, caller_key),
                    ),
                    409,
                )

            try:
                result_records = mutator(data, body, caller_key, identity)
            except PermissionError as exc:
                return jsonify(error=str(exc), code="FORBIDDEN"), 403
            except ValueError as exc:
                return jsonify(error=str(exc), code="INVALID_ACTION"), 400

            now = utcnow()
            row.payload = data
            row.status = data["status"]
            row.title = data["title"]
            row.updated_at = now
            if data["status"] in ("finished", "closed") and row.terminal_at is None:
                row.terminal_at = now

            if result_records:
                for rec in result_records:
                    existing_res = ScoreResult.query.filter_by(
                        lobby_id=rec["lobby_id"], user_id=rec["user_id"]
                    ).first()
                    if existing_res is None:
                        db.session.add(
                            ScoreResult(
                                lobby_id=rec["lobby_id"],
                                user_id=rec["user_id"],
                                preset=rec["preset"],
                                game_name=rec["game_name"],
                                scoring_mode=rec["scoring_mode"],
                                win_direction=rec["win_direction"],
                                final_score=rec["final_score"],
                                rank=rec["rank"],
                                won=rec["won"],
                                rounds_played=rec["rounds_played"],
                                player_count=rec["player_count"],
                                completed_at=now,
                                detail=rec["detail"],
                            )
                        )

            response_body = {"lobby": engine.project_lobby(data, caller_key)}
            _save_receipt(row.id, action_id, caller_key, fingerprint, 200, response_body)
            db.session.commit()
            broadcast = (row.id, row.code, data["revision"])

        if broadcast is not None:
            announce(*broadcast)
        return jsonify(response_body)

    @app.post("/api/score/lobbies/<ref>/join")
    def join_lobby_route(ref):
        def mutate(data, body, caller_key, identity):
            name = (
                identity.username
                if identity is not None
                else str(body.get("displayName") or "").strip()
            )
            icon = identity.profile_icon if identity is not None else "user"
            uid = identity.id if identity is not None else None
            engine.join_lobby(
                data,
                key=caller_key,
                account_id=uid,
                name=name,
                profile_icon=icon,
                claim_member_id=body.get("claimMemberId"),
                team_id=body.get("teamId"),
                new_team_name=body.get("newTeamName"),
            )
        return _mutate_lobby(ref, "join", mutate)

    @app.post("/api/score/lobbies/<ref>/players")
    def add_offline_player_route(ref):
        def mutate(data, body, caller_key, _identity):
            engine.add_offline_player(
                data,
                caller_key=caller_key,
                name=body.get("name", ""),
                team_id=body.get("teamId"),
            )
        return _mutate_lobby(ref, "add_offline_player", mutate)

    @app.post("/api/score/lobbies/<ref>/teams")
    def add_team_route(ref):
        def mutate(data, body, caller_key, _identity):
            engine.add_team(data, caller_key=caller_key, name=body.get("name", ""))
        return _mutate_lobby(ref, "add_team", mutate)

    @app.post("/api/score/lobbies/<ref>/columns/<column_id>/rename")
    def rename_column_route(ref, column_id):
        def mutate(data, body, caller_key, _identity):
            engine.rename_column(
                data,
                caller_key=caller_key,
                column_id=column_id,
                name=body.get("name", ""),
            )
        return _mutate_lobby(ref, f"rename:{column_id}", mutate)

    @app.post("/api/score/lobbies/<ref>/columns/<column_id>/remove")
    def remove_column_route(ref, column_id):
        def mutate(data, _body, caller_key, _identity):
            engine.remove_column(data, caller_key=caller_key, column_id=column_id)
        return _mutate_lobby(ref, f"remove:{column_id}", mutate)

    @app.post("/api/score/lobbies/<ref>/members/<member_id>/team")
    def assign_team_route(ref, member_id):
        def mutate(data, body, caller_key, _identity):
            engine.assign_member_team(
                data,
                caller_key=caller_key,
                member_id=member_id,
                team_id=body.get("teamId", ""),
            )
        return _mutate_lobby(ref, f"assign_team:{member_id}", mutate)

    @app.post("/api/score/lobbies/<ref>/settings")
    def update_settings_route(ref):
        def mutate(data, body, caller_key, _identity):
            engine.update_settings(
                data,
                caller_key=caller_key,
                self_only_lock=body.get("selfOnlyLock"),
            )
        return _mutate_lobby(ref, "settings", mutate)

    @app.post("/api/score/lobbies/<ref>/rounds")
    def add_round_route(ref):
        def mutate(data, _body, caller_key, _identity):
            engine.add_round(data, caller_key=caller_key)
        return _mutate_lobby(ref, "add_round", mutate)

    @app.post("/api/score/lobbies/<ref>/rounds/delete-last")
    def delete_last_round_route(ref):
        def mutate(data, _body, caller_key, _identity):
            engine.delete_last_round(data, caller_key=caller_key)
        return _mutate_lobby(ref, "delete_last_round", mutate)

    @app.post("/api/score/lobbies/<ref>/scores")
    def set_score_route(ref):
        def mutate(data, body, caller_key, _identity):
            engine.set_round_score(
                data,
                caller_key=caller_key,
                round_number=body.get("round"),
                column_id=str(body.get("columnId") or ""),
                data=body,
            )
        return _mutate_lobby(ref, "set_score", mutate)

    @app.post("/api/score/lobbies/<ref>/scores/adjust")
    def adjust_score_route(ref):
        def mutate(data, body, caller_key, _identity):
            engine.adjust_score(
                data,
                caller_key=caller_key,
                column_id=str(body.get("columnId") or ""),
                delta=body.get("delta"),
                round_number=body.get("round"),
            )
        return _mutate_lobby(ref, "adjust_score", mutate)

    @app.post("/api/score/lobbies/<ref>/shoot-moon")
    def shoot_moon_route(ref):
        def mutate(data, body, caller_key, _identity):
            engine.shoot_moon(
                data,
                caller_key=caller_key,
                round_number=body.get("round"),
                column_id=str(body.get("columnId") or ""),
            )
        return _mutate_lobby(ref, "shoot_moon", mutate)

    @app.post("/api/score/lobbies/<ref>/finish")
    def finish_lobby_route(ref):
        def mutate(data, _body, caller_key, _identity):
            return engine.finish_game(data, caller_key=caller_key)
        return _mutate_lobby(ref, "finish", mutate)

    @app.post("/api/score/lobbies/<ref>/leave")
    def leave_lobby_route(ref):
        def mutate(data, _body, caller_key, _identity):
            engine.leave_lobby(data, caller_key=caller_key)
        return _mutate_lobby(ref, "leave", mutate)

    @app.post("/api/score/lobbies/<ref>/close")
    def close_lobby_route(ref):
        def mutate(data, _body, caller_key, _identity):
            engine.close_lobby(data, caller_key=caller_key)
        return _mutate_lobby(ref, "close", mutate)

    @app.get("/api/score/stats")
    def get_stats():
        _caller_key, identity, err = resolve_caller()
        if err:
            return jsonify(error=err[0], code=err[2]), err[1]
        if identity is None:
            return jsonify(error="Sign in to view your game stats.", code="AUTH_REQUIRED"), 401

        rows = ScoreResult.query.filter_by(user_id=identity.id).all()
        total_games = len(rows)
        total_wins = sum(1 for r in rows if r.won)
        overall_win_rate = round((total_wins / total_games) * 100) if total_games else 0

        by_preset = []
        for preset_id in PRESET_ORDER:
            spec = PRESETS[preset_id]
            subset = [r for r in rows if r.preset == preset_id]
            played = len(subset)
            wins = sum(1 for r in subset if r.won)
            win_rate = round((wins / played) * 100) if played else 0
            best_score = None
            if played and preset_id != "bespoke":
                scores = [r.final_score for r in subset]
                best_score = min(scores) if spec.win_direction == "lowest" else max(scores)
            by_preset.append(
                {
                    "preset": preset_id,
                    "label": spec.label,
                    "winDirection": None if preset_id == "bespoke" else spec.win_direction,
                    "gamesPlayed": played,
                    "wins": wins,
                    "winRate": win_rate,
                    "bestScore": best_score,
                }
            )

        return jsonify(
            user={
                "id": str(identity.id),
                "username": identity.username,
                "profileIcon": identity.profile_icon,
            },
            overall={
                "gamesPlayed": total_games,
                "wins": total_wins,
                "winRate": overall_win_rate,
            },
            byPreset=by_preset,
        )

    # Socket.IO handlers for real-time updates
    @socketio.on("connect", namespace="/")
    def on_default_namespace_connect():
        raise ConnectionRefusedError("Namespace not supported.")

    @socketio.on("connect", namespace="/score")
    def on_connect():
        sid = request.sid
        max_sockets = max(1, int(app.config["MAX_SOCKET_CONNECTIONS"]))
        with room_lock:
            if sid not in active_sids and len(active_sids) >= max_sockets:
                raise ConnectionRefusedError("Too many active real-time connections.")
            active_sids.add(sid)
        try:
            caller_key, _identity, err = resolve_caller()
            if err:
                with room_lock:
                    active_sids.discard(sid)
                    sid_principals.pop(sid, None)
                return False
        except AccountsUnavailable:
            with room_lock:
                active_sids.discard(sid)
                sid_principals.pop(sid, None)
            return False
        except BaseException:
            with room_lock:
                active_sids.discard(sid)
                sid_principals.pop(sid, None)
            raise
        if caller_key:
            with room_lock:
                sid_principals[sid] = caller_key
        return True

    @socketio.on("disconnect", namespace="/score")
    def on_disconnect():
        with room_lock:
            active_sids.discard(request.sid)
            sid_principals.pop(request.sid, None)

    @socketio.on("subscribe", namespace="/score")
    def on_subscribe(data=None):
        if not isinstance(data, dict):
            return {"ok": False, "error": "Invalid subscribe payload."}
        ref = data.get("code") or data.get("lobbyId") or ""
        with room_lock:
            row = _find_lobby_by_ref(str(ref))
            if row is None:
                return {"ok": False, "error": "Scoresheet not found."}
            join_room(f"lobby:{row.id}")
            return {"ok": True, "lobbyId": row.id, "code": row.code, "revision": row.payload["revision"]}

    @socketio.on("unsubscribe", namespace="/score")
    def on_unsubscribe(data=None):
        if not isinstance(data, dict):
            return {"ok": False, "error": "Invalid unsubscribe payload."}
        lobby_id = data.get("lobbyId")
        if isinstance(lobby_id, str) and lobby_id:
            leave_room(f"lobby:{lobby_id}")
        return {"ok": True}

    def compact_terminal_storage():
        """Compact closed/finished lobbies and receipts older than 24h. Never touches active lobbies."""
        cutoff = utcnow() - COMPACTION_AGE
        with app.app_context():
            with room_lock:
                ScoreReceipt.query.filter(ScoreReceipt.created_at < cutoff).delete()
                ScoreLobby.query.filter(
                    ScoreLobby.status == "closed",
                    ScoreLobby.terminal_at.isnot(None),
                    ScoreLobby.terminal_at < cutoff,
                ).delete()
                db.session.commit()

    app.extensions["score.compact"] = compact_terminal_storage

    if app.config["ENABLE_COMPACTION"]:
        def _loop():
            while not stop_compaction.wait(3600):
                try:
                    compact_terminal_storage()
                except Exception:
                    app.logger.exception("Score compaction sweep failed")

        threading.Thread(target=_loop, daemon=True, name="score-compaction").start()

    return app
