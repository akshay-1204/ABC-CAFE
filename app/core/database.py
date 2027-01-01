from collections.abc import Generator
from sqlalchemy import create_engine, event, text, inspect
from sqlalchemy.orm import Session, sessionmaker
from app.core.config import settings
from app.models.base import Base

postgres = settings.database_url.startswith("postgresql")
engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True,
                       connect_args={"connect_timeout": 10} if postgres else {"check_same_thread": False})
if not postgres:
    import uuid
    @event.listens_for(engine, "connect")
    def sqlite_uuid(dbapi_connection, _):
        dbapi_connection.create_function("gen_random_uuid", 0, lambda: uuid.uuid4().hex)
if postgres:
    engine = engine.execution_options(schema_translate_map={None: "public"})
SessionLocal = sessionmaker(bind=engine, autoflush=False)

def create_tables():
    with engine.begin() as connection:
        if postgres:
            if connection.scalar(text("SELECT current_database()")) != "neondb":
                raise RuntimeError("Expected Neon database neondb")
            connection.execute(text("SET LOCAL search_path TO public, pg_catalog"))
            connection.execute(text("SELECT pg_advisory_xact_lock(731942001)"))
        Base.metadata.create_all(connection)
        columns = {c["name"] for c in inspect(connection).get_columns("orders", schema="public" if postgres else None)}
        target = "public.orders" if postgres else "orders"
        clause = "ADD COLUMN IF NOT EXISTS" if postgres else "ADD COLUMN"
        if "source" not in columns:
            connection.execute(text(f"ALTER TABLE {target} {clause} source VARCHAR(20) NOT NULL DEFAULT 'COUNTER'"))
        if "table_id" not in columns:
            connection.execute(text(f"ALTER TABLE {target} {clause} table_id INTEGER"))
        upgrade_order_ids(connection, target, columns)


def upgrade_order_ids(connection, target, columns):
    from app.services.order_ids import allocate_number, legacy_day
    import re
    from sqlalchemy import select
    from app.models.base import OrderNumberCounter
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    is_pg = connection.dialect.name == "postgresql"
    clause = "ADD COLUMN IF NOT EXISTS" if is_pg else "ADD COLUMN"
    if "order_uuid" not in columns:
        connection.execute(text(f"ALTER TABLE {target} {clause} order_uuid {'UUID' if is_pg else 'CHAR(32)'}"))
    if "display_number" not in columns:
        connection.execute(text(f"ALTER TABLE {target} {clause} display_number VARCHAR(32)"))
    if "request_id" not in columns:
        connection.execute(text(f"ALTER TABLE {target} {clause} request_id {'UUID' if is_pg else 'CHAR(32)'}"))
    if "request_fingerprint" not in columns:
        connection.execute(text(f"ALTER TABLE {target} {clause} request_fingerprint VARCHAR(64)"))
    connection.execute(text(f"CREATE UNIQUE INDEX IF NOT EXISTS uq_orders_request_id ON {target} (request_id)"))
    connection.execute(text(f"UPDATE {target} SET order_uuid = gen_random_uuid() WHERE order_uuid IS NULL"))
    if is_pg:
        details = {c["name"]: c for c in inspect(connection).get_columns("orders", schema="public")}
        if "gen_random_uuid" not in (details["order_uuid"]["default"] or ""):
            connection.execute(text(f"ALTER TABLE {target} ALTER COLUMN order_uuid SET DEFAULT gen_random_uuid()"))
        if details["order_uuid"]["nullable"]:
            connection.execute(text(f"ALTER TABLE {target} ALTER COLUMN order_uuid SET NOT NULL"))
    missing = connection.execute(text(f"SELECT id, created_at FROM {target} WHERE display_number IS NULL ORDER BY created_at, id")).all()
    if missing:
        # Reconcile counters before filling partially upgraded databases.
        counters = OrderNumberCounter.__table__
        insert = pg_insert if is_pg else sqlite_insert
        for (number,) in connection.execute(text(f"SELECT display_number FROM {target} WHERE display_number IS NOT NULL")):
            match = re.fullmatch(r"CC-(\d{8})-(\d+)", number)
            if not match:
                continue
            from datetime import datetime
            day = datetime.strptime(match[1], "%Y%m%d").date()
            value = int(match[2])
            stmt = insert(counters).values(day=day, last_value=value)
            stmt = stmt.on_conflict_do_update(index_elements=[counters.c.day],
                set_={"last_value": func_max_counter(counters, stmt, is_pg)})
            connection.execute(stmt)
        for row in missing:
            number = allocate_number(connection, legacy_day(row.created_at))
            connection.execute(text(f"UPDATE {target} SET display_number=:number WHERE id=:id"),
                               {"number": number, "id": row.id})
    if is_pg and details["display_number"]["nullable"]:
        connection.execute(text(f"ALTER TABLE {target} ALTER COLUMN display_number SET NOT NULL"))
    connection.execute(text(f"CREATE UNIQUE INDEX IF NOT EXISTS uq_orders_order_uuid ON {target} (order_uuid)"))
    connection.execute(text(f"CREATE UNIQUE INDEX IF NOT EXISTS uq_orders_display_number ON {target} (display_number)"))
    if is_pg:
        # Attach the unique indexes as constraints without rebuilding them.
        for name in ("uq_orders_order_uuid", "uq_orders_display_number", "uq_orders_request_id"):
            connection.execute(text(f"""
                DO $$ BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                        WHERE conrelid = 'public.orders'::regclass AND conname = '{name}') THEN
                        ALTER TABLE public.orders ADD CONSTRAINT {name} UNIQUE USING INDEX {name};
                    END IF;
                END $$
            """))


def func_max_counter(table, statement, is_pg):
    from sqlalchemy import case
    return case((table.c.last_value > statement.excluded.last_value, table.c.last_value),
                else_=statement.excluded.last_value)


def get_db() -> Generator[Session, None, None]:
    with SessionLocal() as db:
        yield db

