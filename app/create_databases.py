"""Creates the development database and the separate one for tests: python -m app.create_databases

Safe to run again. It never changes or deletes a database that is already there.
"""

import sys

import psycopg
from psycopg import sql

from app.core.config import get_settings


def main() -> None:
    s = get_settings()
    try:
        connection = psycopg.connect(
            host=s.db_host,
            port=s.db_port,
            user=s.db_user,
            password=s.db_password.get_secret_value(),
            dbname="postgres",
            connect_timeout=5,
            autocommit=True,
        )
    except psycopg.OperationalError as e:
        sys.exit(f"Could not connect to PostgreSQL. Is it running, and is DB_PASSWORD in .env right?\n{e}")
    with connection:
        for name in (s.db_name, f"{s.db_name}_test"):
            if connection.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
                print(f"{name}: already there")
            else:
                query = sql.SQL("CREATE DATABASE {} ENCODING 'UTF8' TEMPLATE template0")
                connection.execute(query.format(sql.Identifier(name)))
                print(f"{name}: created")


if __name__ == "__main__":
    main()
