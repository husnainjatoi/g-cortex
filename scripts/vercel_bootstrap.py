"""Idempotent Vercel build-time database bootstrap (migrations + first-time seed).

Runs during `vercel build` when a hosted PostgreSQL database is connected.
- Always applies pending SQL migrations from `migrations/` (tracked in `schema_migrations`).
- Seeds initial campus data ONLY when the `users` table is empty, so later deploys never
  overwrite production data or user passwords.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _target_database_url() -> str | None:
    for key in ("DATABASE_URL_UNPOOLED", "POSTGRES_URL_NON_POOLING", "DATABASE_URL", "POSTGRES_URL"):
        val = (os.getenv(key) or "").strip()
        if val and "localhost" not in val and "127.0.0.1" not in val:
            return val
    return None


def main() -> None:
    url = _target_database_url()
    if not url:
        print("[bootstrap] No remote PostgreSQL URL found; skipping DB bootstrap.")
        return

    # Use the direct (non-pooled) URL for DDL migrations and seeding.
    os.environ["DATABASE_URL"] = url

    from app import db, migrate, seed_catalogue, seed_portal
    from app.services.curriculum import SYSTEM
    import seed_db

    db.reset_pool()
    print("[bootstrap] Running database migrations...")
    applied = migrate.run(verbose=True)
    print(f"[bootstrap] Migrations complete ({len(applied)} newly applied).")

    row = db.query_one("SELECT COUNT(*) AS n FROM users")
    user_count = int(row["n"]) if row else 0
    if user_count == 0:
        print("[bootstrap] Empty database detected — running initial seed...")
        seed_db.seed()
        seed_portal.seed()
        summary = seed_catalogue.complete_catalogue(SYSTEM)
        print(f"[bootstrap] Initial seed complete: {summary}")
    else:
        print(f"[bootstrap] Database already initialized ({user_count} users); skipping initial seed.")


if __name__ == "__main__":
    main()
