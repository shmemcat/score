"""Idempotent account deletion callback for Score records."""

import copy
import re
import secrets
from flask import jsonify, request
from sqlalchemy.exc import SQLAlchemyError

from .models import DeletedAccount, ScoreLobby, ScoreReceipt, ScoreResult, db
from .time_utils import iso_utc, utcnow


def register_cleanup(app, lock, announce, disconnect_principal=None):
    @app.post("/_internal/games/v1/score/delete-user")
    def delete_user():
        expected = app.config["GAME_ACCOUNT_TOKENS"].get("score", "")
        authorization = request.headers.get("Authorization", "")
        try:
            authorized = secrets.compare_digest(
                authorization.encode("utf-8"), ("Bearer " + expected).encode("utf-8")
            )
        except UnicodeEncodeError:
            authorized = False
        if (
            len(expected) < 32
            or request.headers.get("X-Cards-Service") != "accounts"
            or not authorized
        ):
            return jsonify(error="Not authorized"), 401

        value = request.get_json(silent=True)
        if (
            not isinstance(value, dict)
            or type(value.get("user_id")) is not int
            or not 0 < value["user_id"] < 2**63
            or not isinstance(value.get("request_id"), str)
            or not re.fullmatch(r"[a-f0-9]{32}", value["request_id"])
        ):
            return jsonify(error="Invalid deletion request"), 400

        uid = value["user_id"]
        receipt = value["request_id"]
        principal = f"account:{uid}"
        changed = []
        already_deleted = False

        try:
            with lock:
                if db.session.get(DeletedAccount, uid) is not None:
                    already_deleted = True
                else:
                    now = utcnow()
                    db.session.add(
                        DeletedAccount(user_id=uid, request_id=receipt, deleted_at=now)
                    )
                    touched_lobby_ids: set[str] = set()
                    for row in ScoreLobby.query.all():
                        data = copy.deepcopy(row.payload)
                        touched = False
                        for member in data.get("members", []):
                            if member.get("key") == principal or member.get("accountId") == uid:
                                member.update(
                                    key=None,
                                    accountId=None,
                                    name="Deleted player",
                                    profileIcon="user",
                                    offline=True,
                                )
                                touched = True
                        if not touched:
                            continue
                        touched_lobby_ids.add(row.id)
                        if data.get("settings", {}).get("scoringMode") == "individual":
                            member_by_id = {m["id"]: m for m in data["members"]}
                            for col in data.get("columns", []):
                                if len(col["memberIds"]) == 1:
                                    m = member_by_id.get(col["memberIds"][0])
                                    if m and m["name"] == "Deleted player":
                                        col["name"] = "Deleted player"
                        active_members = [
                            m for m in data["members"] if m.get("key") is not None
                        ]
                        if data["status"] == "active":
                            if not active_members:
                                data["status"] = "closed"
                                data["closedReason"] = "account_deleted"
                                data["hostMemberId"] = ""
                                row.status = "closed"
                                row.terminal_at = now
                            elif not any(
                                m["id"] == data.get("hostMemberId") for m in active_members
                            ):
                                data["hostMemberId"] = active_members[0]["id"]
                        data["revision"] = int(data.get("revision", 0)) + 1
                        data["updatedAt"] = iso_utc(now)
                        row.payload = data
                        row.updated_at = now
                        changed.append((row.id, row.code, data["revision"]))

                    ScoreResult.query.filter_by(user_id=uid).delete(synchronize_session=False)
                    receipt_lobby_ids = {
                        lobby_id
                        for (lobby_id,) in ScoreReceipt.query.filter_by(principal=principal)
                        .with_entities(ScoreReceipt.lobby_id)
                        .all()
                    }
                    all_touched_lobby_ids = touched_lobby_ids | receipt_lobby_ids
                    ScoreReceipt.query.filter_by(principal=principal).delete(
                        synchronize_session=False
                    )
                    if all_touched_lobby_ids:
                        ScoreReceipt.query.filter(
                            ScoreReceipt.lobby_id.in_(all_touched_lobby_ids)
                        ).delete(synchronize_session=False)
                    db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            app.logger.exception("Score account deletion failed for user %s", uid)
            return jsonify(error="Database temporarily unavailable"), 503

        if disconnect_principal is not None:
            disconnect_principal(principal)
        if not already_deleted:
            for lobby_id, code, revision in changed:
                announce(lobby_id, code, revision)
        return jsonify(version=1, deleted=True, request_id=receipt)
