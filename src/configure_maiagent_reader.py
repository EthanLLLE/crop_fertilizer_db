#!/usr/bin/env python3
"""Create a least-privilege PostgreSQL login for MaiAgent Text-to-SQL."""

from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
ROLE = "maiagent_reader"
VIEWS = (
    "v_agent_categories",
    "v_agent_crop_knowledge",
    "v_agent_fertilizer_tables",
    "v_agent_data_quality",
    "v_agent_fertilizer_recommendations",
    "v_agent_cultivation_recommendations",
    "v_agent_fertilizer_amounts",
)


def build_reader_url(database_url: str, reader_password: str) -> str:
    parsed = urlsplit(database_url)
    admin_username = parsed.username or ""
    project_ref = admin_username.split(".", 1)[1] if "." in admin_username else "PROJECT_REF"
    reader_username = f"{ROLE}.{project_ref}"
    host = parsed.hostname or "POOLER_HOST"
    port = parsed.port or 5432
    netloc = f"{quote(reader_username)}:{quote(reader_password, safe='')}@{host}:{port}"
    query = parsed.query or "sslmode=require"
    if "sslmode=" not in query:
        query += "&sslmode=require"
    return urlunsplit((parsed.scheme or "postgresql", netloc, parsed.path or "/postgres", query, ""))


def main() -> int:
    import psycopg
    from dotenv import load_dotenv
    from psycopg import sql

    parser = argparse.ArgumentParser(description="Configure the MaiAgent read-only database role")
    parser.add_argument("--database-url", help="Overrides DATABASE_URL from .env")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    database_url = args.database_url or os.getenv("DATABASE_URL")
    if not database_url:
        raise SystemExit("DATABASE_URL is required in .env")
    reader_password = os.getenv("MAIAGENT_DB_PASSWORD") or getpass.getpass(
        "請設定MaiAgent唯讀資料庫密碼（至少20字元，不會寫入檔案）："
    )
    if len(reader_password) < 20:
        raise SystemExit("MAIAGENT_DB_PASSWORD must contain at least 20 characters")

    role = sql.Identifier(ROLE)
    with psycopg.connect(database_url, connect_timeout=20) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=%s)", (ROLE,))
            exists = cursor.fetchone()[0]
            if not exists:
                cursor.execute(sql.SQL("CREATE ROLE {} LOGIN").format(role))
            cursor.execute(
                sql.SQL("ALTER ROLE {} PASSWORD {} CONNECTION LIMIT 3").format(
                    role, sql.Literal(reader_password)
                )
            )
            cursor.execute(sql.SQL("ALTER ROLE {} SET search_path TO fertilizer, public").format(role))
            cursor.execute("SELECT current_database()")
            database_name = cursor.fetchone()[0]
            cursor.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(database_name), role
                )
            )
            cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA fertilizer TO {}").format(role))
            cursor.execute(sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(role))
            cursor.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA fertilizer FROM {}").format(role))
            cursor.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA fertilizer FROM {}").format(role))
            cursor.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL FUNCTIONS IN SCHEMA fertilizer FROM {}").format(role))
            for view in VIEWS:
                cursor.execute(
                    sql.SQL("GRANT SELECT ON fertilizer.{} TO {}").format(
                        sql.Identifier(view), role
                    )
                )
            cursor.execute(
                """SELECT count(*) FROM information_schema.role_table_grants
                   WHERE grantee=%s AND table_schema='fertilizer'
                     AND privilege_type NOT IN ('SELECT')""",
                (ROLE,),
            )
            unexpected = cursor.fetchone()[0]
            if unexpected:
                raise RuntimeError(f"Reader role unexpectedly has {unexpected} non-SELECT grants")
    reader_url = build_reader_url(database_url, reader_password)
    print(f"Role {ROLE} is ready with SELECT access to {len(VIEWS)} agent views only")
    print("\nMaiAgent connection string（請直接複製到後台，不要上傳GitHub）：")
    print(reader_url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
