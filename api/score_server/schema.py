"""Explicit schema versioning for the Score service."""

import argparse
import sys
from sqlalchemy import inspect
from .models import SchemaVersion, db
from .time_utils import utcnow

SCHEMA_VERSION = 1


def current_version():
    inspector = inspect(db.engine)
    if not inspector.has_table(SchemaVersion.__tablename__):
        return 0
    row = db.session.query(SchemaVersion).order_by(SchemaVersion.version.desc()).first()
    return row.version if row else 0


def schema_ready():
    return current_version() >= SCHEMA_VERSION


def upgrade():
    db.create_all()
    if current_version() < SCHEMA_VERSION:
        row = db.session.get(SchemaVersion, SCHEMA_VERSION)
        if row is None:
            db.session.add(SchemaVersion(version=SCHEMA_VERSION, applied_at=utcnow()))
        db.session.commit()
    return SCHEMA_VERSION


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
            print(f"score schema upgraded to version {version}")
            return 0
        version = current_version()
        if version >= SCHEMA_VERSION:
            print(f"score schema ready (version {version})")
            return 0
        print(f"score schema not ready (current={version}, expected={SCHEMA_VERSION})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
