"""Safe local development database reset helper (never drops production DB silently)."""

import argparse
from pathlib import Path
import sys

# Ensure backend app package is importable when executed directly
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import build_engine, ensure_owner_user, get_session_factory, init_database  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Reset local development database schema cleanly (forbidden when APP_ENV=production)."
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Confirm dropping and recreating all database tables in non-production.",
    )
    args = parser.parse_args()

    settings = get_settings()
    if settings.app_env.strip().lower() == "production":
        print("ERROR: Refusing to reset database when APP_ENV=production.", file=sys.stderr)
        return 1

    if not args.yes:
        print("Dry-run: pass --yes to drop and recreate all tables cleanly.")
        return 0

    engine = build_engine(settings)
    Base.metadata.drop_all(bind=engine)
    init_database(engine)
    db = get_session_factory(engine)()
    try:
        ensure_owner_user(db, settings)
    finally:
        db.close()

    print(f"Database reset completed cleanly for {settings.database_url}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
