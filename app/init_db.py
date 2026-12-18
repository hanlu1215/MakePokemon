"""Initialise the SQLite database and local data directories.

Usage:  python -m app.init_db
"""
from __future__ import annotations

from .config import Settings
from .db import Database


def main() -> int:
    settings = Settings.from_env()
    settings.ensure_dirs()
    db = Database(settings.db_url)
    try:
        db.init_db()
    finally:
        db.dispose()
    print("[OK] Data directories ready:")
    print(f"     data:   {settings.data_dir}")
    print(f"     cards:  {settings.cards_dir}")
    print(f"     output: {settings.output_dir / 'pdf'}")
    print(f"[OK] SQLite initialised: {settings.db_url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
