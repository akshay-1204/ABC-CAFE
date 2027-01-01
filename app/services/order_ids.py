from datetime import date, timezone
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.models.base import Order, OrderNumberCounter

IST = ZoneInfo("Asia/Kolkata")


def allocate_number(connection, day):
    table = OrderNumberCounter.__table__
    insert = pg_insert if connection.dialect.name == "postgresql" else sqlite_insert
    statement = insert(table).values(day=day, last_value=1)
    statement = statement.on_conflict_do_update(
        index_elements=[table.c.day], set_={"last_value": table.c.last_value + 1}
    ).returning(table.c.last_value)
    value = connection.scalar(statement)
    return f"CC-{day:%Y%m%d}-{value:04d}"


def resolve_order(db, identifier):
    # Accept legacy numeric links while all new clients use the UUID.
    try:
        key = UUID(str(identifier))
    except ValueError:
        return db.get(Order, int(identifier)) if str(identifier).isdigit() else None
    return db.scalar(select(Order).where(Order.order_uuid == key))


def lock_order(db, identifier):
    """Serialize status, payment and void mutations of a single bill."""
    try:
        condition = Order.order_uuid == UUID(str(identifier))
    except ValueError:
        if not str(identifier).isdigit():
            return None
        condition = Order.id == int(identifier)
    if db.bind.dialect.name == "sqlite":
        # SQLite lacks SELECT FOR UPDATE. Acquire its writer lock before reading.
        db.execute(update(Order).where(condition).values(status=Order.status, updated_at=Order.updated_at))
    return db.scalar(select(Order).where(condition).with_for_update().execution_options(populate_existing=True))


def today_india():
    from datetime import datetime
    return datetime.now(IST).date()


def legacy_day(value):
    if isinstance(value, str):
        from datetime import datetime
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(IST).date()
