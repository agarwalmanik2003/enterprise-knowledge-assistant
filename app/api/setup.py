"""Apply only the API migration after Phase 9 checkpoint setup."""

from pathlib import Path
from app.database.connection import get_connection

MIGRATION = Path(__file__).parents[1] / "database/migrations/004_api_sessions.sql"

if __name__ == "__main__":
    with get_connection() as conn:
        conn.execute(MIGRATION.read_text(encoding="utf-8"))
    print("API session and request tables ready.")
