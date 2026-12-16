"""CLI helper to apply Alembic database migrations safely against DATABASE_URL."""

import argparse
from pathlib import Path
import sys
from urllib.parse import urlsplit, urlunsplit

from alembic import command
from alembic.config import Config
from dotenv import load_dotenv

PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

load_dotenv(PROJECT_ROOT / ".env", override=False)

from app.core.config import get_settings  # noqa: E402


def mask_database_url(database_url: str) -> str:
    """Return a log-safe database URL with credentials redacted."""
    parts = urlsplit(database_url)
    host = parts.hostname or "unknown-host"
    port = f":{parts.port}" if parts.port else ""
    user_prefix = f"{parts.username}:***@" if parts.username else ""
    safe_netloc = f"{user_prefix}{host}{port}"
    return urlunsplit((parts.scheme, safe_netloc, parts.path, "", ""))


def run_migrations(*, revision: str = "head", sql_only: bool = False) -> None:
    """Execute Alembic upgrade against the configured DATABASE_URL."""
    alembic_ini_path = PROJECT_ROOT / "alembic.ini"
    if not alembic_ini_path.is_file():
        raise FileNotFoundError(f"alembic.ini not found at {alembic_ini_path}")

    get_settings.cache_clear()
    settings = get_settings()
    if not settings.database_url.strip():
        raise ValueError("DATABASE_URL must be configured before running migrations.")

    masked_target = mask_database_url(settings.async_database_url)
    mode = "dry-run SQL preview" if sql_only else "online upgrade"
    print(f"[documesh-migrate] Running Alembic {mode} -> {revision}")
    print(f"[documesh-migrate] Target database: {masked_target}")

    alembic_cfg = Config(str(alembic_ini_path))
    alembic_cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", settings.async_database_url)

    command.upgrade(alembic_cfg, revision, sql=sql_only)
    if not sql_only:
        print(f"[documesh-migrate] Migrations successfully applied up to '{revision}'.")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the migration helper script."""
    parser = argparse.ArgumentParser(
        description="Apply Alembic migrations to Neon or local PostgreSQL (+ pgvector).",
    )
    parser.add_argument(
        "--revision",
        default="head",
        help="Target Alembic revision (default: head).",
    )
    parser.add_argument(
        "--sql",
        action="store_true",
        help="Generate offline SQL preview without connecting to the database.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint returning exit code 0 on success and 1 on failure."""
    args = parse_args(argv)
    try:
        run_migrations(revision=args.revision, sql_only=args.sql)
    except Exception as exc:
        print(f"[documesh-migrate] ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
