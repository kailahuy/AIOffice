from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from app.config import settings

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

class Base(DeclarativeBase):
    pass


def ensure_schema_compat():
    """Apply minimal idempotent compatibility changes for existing local DBs."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    with engine.begin() as connection:
        if "workflow_jobs" in tables:
            columns = {
                column["name"]
                for column in inspect(engine).get_columns("workflow_jobs")
            }
            if "input_ids" not in columns:
                connection.execute(
                    text(
                        "ALTER TABLE workflow_jobs "
                        "ADD COLUMN input_ids JSON DEFAULT '[]' NOT NULL"
                    )
                )
        for table in ("projects", "workflow_jobs", "project_inputs"):
            if table not in tables:
                continue
            columns = {
                column["name"] for column in inspect(engine).get_columns(table)
            }
            if "tenant_id" not in columns:
                connection.execute(text(
                    f"ALTER TABLE {table} "
                    "ADD COLUMN tenant_id VARCHAR(100) DEFAULT 'local' NOT NULL"
                ))
            if "owner_id" not in columns:
                connection.execute(text(
                    f"ALTER TABLE {table} "
                    "ADD COLUMN owner_id VARCHAR(100) DEFAULT 'local-user' NOT NULL"
                ))

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
