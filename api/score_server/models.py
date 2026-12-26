"""SQLAlchemy models for the Score service (zero cross-service foreign keys)."""

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import Boolean, DateTime, Index, Integer, JSON, String, UniqueConstraint
from .time_utils import utcnow

db = SQLAlchemy()


class ScoreLobby(db.Model):
    __tablename__ = "score_lobbies_v1"

    id = db.Column(String(36), primary_key=True)
    code = db.Column(String(4), nullable=False, index=True)
    status = db.Column(String(16), nullable=False, default="active", index=True)
    preset = db.Column(String(32), nullable=False, index=True)
    title = db.Column(String(64), nullable=False)
    payload = db.Column(JSON, nullable=False)
    created_at = db.Column(DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    terminal_at = db.Column(DateTime, nullable=True, index=True)

    __table_args__ = (
        Index("ix_score_lobbies_v1_code_status", "code", "status"),
    )


class ScoreResult(db.Model):
    __tablename__ = "score_results_v1"

    id = db.Column(Integer, primary_key=True, autoincrement=True)
    lobby_id = db.Column(String(36), nullable=False, index=True)
    user_id = db.Column(Integer, nullable=False, index=True)
    preset = db.Column(String(32), nullable=False, index=True)
    game_name = db.Column(String(64), nullable=False)
    scoring_mode = db.Column(String(16), nullable=False)
    win_direction = db.Column(String(16), nullable=False)
    final_score = db.Column(Integer, nullable=False)
    rank = db.Column(Integer, nullable=False)
    won = db.Column(Boolean, nullable=False)
    rounds_played = db.Column(Integer, nullable=False)
    player_count = db.Column(Integer, nullable=False)
    completed_at = db.Column(DateTime, nullable=False, default=utcnow, index=True)
    detail = db.Column(JSON, nullable=False, default=dict)

    __table_args__ = (
        UniqueConstraint("lobby_id", "user_id", name="uq_score_results_v1_lobby_user"),
        Index("ix_score_results_v1_user_preset_completed", "user_id", "preset", "completed_at"),
    )


class ScoreReceipt(db.Model):
    __tablename__ = "score_receipts_v1"

    lobby_id = db.Column(String(36), primary_key=True)
    action_id = db.Column(String(64), primary_key=True)
    principal = db.Column(String(96), nullable=False)
    fingerprint = db.Column(String(64), nullable=False)
    status_code = db.Column(Integer, nullable=False)
    response = db.Column(JSON, nullable=False)
    created_at = db.Column(DateTime, nullable=False, default=utcnow, index=True)


class DeletedAccount(db.Model):
    __tablename__ = "score_deleted_accounts_v1"

    user_id = db.Column(Integer, primary_key=True)
    request_id = db.Column(String(32), nullable=False)
    deleted_at = db.Column(DateTime, nullable=False, default=utcnow)


class SchemaVersion(db.Model):
    __tablename__ = "score_schema_version"

    version_num = db.Column(String(64), primary_key=True)
    applied_at = db.Column(DateTime, nullable=False, default=utcnow)
