"""Copy the offline oncology SQLite database into the configured empty PostgreSQL database."""
import sys
from pathlib import Path

from sqlalchemy import create_engine, select, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def migrate():
    from database import Base, engine

    source = ROOT / "oncology_db.db"
    if not source.is_file() or engine.dialect.name != "postgresql":
        raise RuntimeError("Expected oncology_db.db and a PostgreSQL DATABASE_URL")
    sqlite = create_engine("sqlite:///" + source.as_posix())
    with sqlite.connect() as src, engine.begin() as dst:
        src.exec_driver_sql("BEGIN")
        for table in Base.metadata.sorted_tables:
            dst.execute(text(f'LOCK TABLE "{table.name}" IN ACCESS EXCLUSIVE MODE'))
            query = select(table).order_by(table.c.id)
            rows = src.execute(query).mappings().all()
            existing = dst.execute(query).mappings().all()
            if existing and existing != rows:
                raise RuntimeError(f"Destination differs from source in {table.name}")
            if rows and not existing:
                dst.execute(table.insert(), [dict(row) for row in rows])
                dst.execute(text(f'ALTER SEQUENCE "{table.name}_id_seq" RESTART WITH {rows[-1]["id"] + 1}'))
            if dst.execute(query).mappings().all() != rows:
                raise RuntimeError(f"Verification failed for {table.name}")
            print(f"{table.name}: {len(rows)} verified")


if __name__ == "__main__":
    migrate()
