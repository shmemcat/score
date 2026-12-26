"""Explicit schema versioning for the Score service."""

import argparse
import sys
from sqlalchemy import inspect
from .models import SchemaVersion, db
from .time_utils import utcnow

SCHEMA_REVISION = "score_001"


def current_version() -> str | None:
    inspector = inspect(db.engine)
    if not inspector.has_table(SchemaVersion.__tablename__):
        return None
    row = (
        db.session.query(SchemaVersion)
        .order_by(SchemaVersion.applied_at.desc(), SchemaVersion.version_num.desc())
        .first()
    )
    return row.version_num if row else None


def schema_ready() -> bool:
    return current_version() == SCHEMA_REVISION


def upgrade() -> str:
    db.create_all()
    if current_version() != SCHEMA_REVISION:
        SchemaVersion.query.delete()
        db.session.add(SchemaVersion(version_num=SCHEMA_REVISION, applied_at=utcnow()))
        db.session.commit()
    return SCHEMA_REVISION


upgrade_schema = upgrade


def main(argv=None):
    parser = argparse.ArgumentParser(description="Manage Score database schema.")
    parser.add_argument("command", choices=["upgrade", "check"])
    args = parser.parse_args(argv)
    from .application import create_app

    app = create_app({"AUTO_CREATE_SCHEMA": False, "REQUIRE_ACCOUNTS": False})
    with app.app_context():
        if args.command == "upgrade":
            version = upgrade()
            print(f"score schema upgraded to {version}")
            return 0
        version = current_version()
        if version == SCHEMA_REVISION:
            print(f"score schema ready ({version})")
            return 0
        print(
            f"score schema not ready (current={version}, expected={SCHEMA_REVISION})",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
