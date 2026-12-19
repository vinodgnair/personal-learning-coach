from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
import sqlite3
from uuid import uuid4

MIGRATIONS = Path(__file__).with_name("migrations")


def new_id() -> str:
    return str(uuid4())


def now() -> str:
    return datetime.now(UTC).isoformat()


class Database:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY)"
            )
            for migration in sorted(MIGRATIONS.glob("*.sql")):
                version = int(migration.name.partition("_")[0])
                applied = connection.execute(
                    "SELECT 1 FROM schema_migrations WHERE version = ?", (version,)
                ).fetchone()
                if not applied:
                    connection.executescript(
                        f"BEGIN IMMEDIATE;\n{migration.read_text(encoding='utf-8')}\n"
                        f"INSERT INTO schema_migrations VALUES ({version});\nCOMMIT;"
                    )
        with self.connect(write=True) as connection:
            connection.execute(
                "UPDATE attempts SET status = 'submitted', evaluation_token = NULL WHERE status = 'evaluating'"
            )
