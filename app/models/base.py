from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, Uuid, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class AdminUser(Base):
    __tablename__ = "admin_users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    items: Mapped[list["MenuItem"]] = relationship(back_populates="category")


class CafeTable(Base):
    __tablename__ = "cafe_tables"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class MenuItem(Base):
    __tablename__ = "menu_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"), index=True)
    name: Mapped[str] = mapped_column(String(150), index=True)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    image: Mapped[str] = mapped_column(String(500), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    visible: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
    category: Mapped[Category] = relationship(back_populates="items")


class OrderNumberCounter(Base):
    __tablename__ = "order_number_counters"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    last_value: Mapped[int] = mapped_column(BigInteger, nullable=False)


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (Index("uq_orders_order_uuid", "order_uuid", unique=True),
                      Index("uq_orders_display_number", "display_number", unique=True),
                      Index("uq_orders_request_id", "request_id", unique=True))

    id: Mapped[int] = mapped_column(primary_key=True)
    order_uuid: Mapped[UUID] = mapped_column(Uuid, nullable=False, server_default=text("(gen_random_uuid())"))
    request_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    request_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    display_number: Mapped[str] = mapped_column(String(32), nullable=False)
    customer_name: Mapped[str] = mapped_column(String(150), default="Walk-in customer")
    source: Mapped[str] = mapped_column(String(20), default="COUNTER", server_default="COUNTER")
    table_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    table_name: Mapped[str] = mapped_column(String(60), default="Parcel")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    payment: Mapped[str] = mapped_column(String(20), default="Pending")
    status: Mapped[str] = mapped_column(String(20), default="New", index=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
    lines: Mapped[list["OrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan")
    status_history: Mapped[list["OrderStatusHistory"]] = relationship(back_populates="order", cascade="all, delete-orphan")
    void_record: Mapped["OrderVoid | None"] = relationship(back_populates="order", uselist=False)


class OrderVoid(Base):
    """One immutable audit record per voided bill; original lines stay on Order."""
    __tablename__ = "order_voids"
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), primary_key=True)
    reason: Mapped[str] = mapped_column(String(250), nullable=False)
    admin_id: Mapped[int] = mapped_column(ForeignKey("admin_users.id"), nullable=False)
    admin_username: Mapped[str] = mapped_column(String(80), nullable=False)
    original_payment: Mapped[str] = mapped_column(String(20), nullable=False)
    original_status: Mapped[str] = mapped_column(String(20), nullable=False)
    original_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    voided_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    order: Mapped[Order] = relationship(back_populates="void_record")


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    menu_item_id: Mapped[int | None] = mapped_column(ForeignKey("menu_items.id"), nullable=True)
    item_name: Mapped[str] = mapped_column(String(150))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    quantity: Mapped[int] = mapped_column(Integer)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    order: Mapped[Order] = relationship(back_populates="lines")


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    old_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    new_status: Mapped[str] = mapped_column(String(20))
    changed_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    order: Mapped[Order] = relationship(back_populates="status_history")


class ArchivedMonth(Base):
    __tablename__ = "archived_months"

    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(7), unique=True)
    bill_count: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    archived_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())



class AdminSetupState(Base):
    __tablename__ = "admin_setup_state"
    id: Mapped[int] = mapped_column(primary_key=True)
    initialized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
