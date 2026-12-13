"""Floor and space-unit types for the workbench space domain."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class BusinessRow:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    org_id: Mapped[UUID]
    site_id: Mapped[UUID]
    created_by: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now(), onupdate=sa.func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))


class Floor(BusinessRow, Base):
    __tablename__ = "floor"
    __table_args__ = (
        sa.CheckConstraint("rentable_area >= 0 AND rentable_area <> 'NaN'::numeric", name="ck_floor_rentable_area"),
        sa.UniqueConstraint("site_id", "code", name="uq_floor_site_code"),
        sa.UniqueConstraint("org_id", "site_id", "id", name="uq_floor_scope_id"),
    )

    code: Mapped[str] = mapped_column(sa.String(40))
    name: Mapped[str] = mapped_column(sa.String(120))
    rentable_area: Mapped[Decimal] = mapped_column(sa.Numeric(12, 2))


class SpaceUnit(BusinessRow, Base):
    __tablename__ = "space_unit"
    __table_args__ = (
        sa.ForeignKeyConstraint(["org_id", "site_id", "floor_id"], ["floor.org_id", "floor.site_id", "floor.id"], name="fk_unit_scoped_floor"),
        sa.UniqueConstraint("site_id", "code", name="uq_unit_site_code"),
        sa.CheckConstraint("unit_type IN ('private_office', 'open_area', 'meeting_room', 'talk_room', 'multi_hall', 'studio')", name="ck_unit_type"),
        sa.CheckConstraint("status IN ('available', 'reserved', 'leased', 'maintenance', 'disabled')", name="ck_unit_status"),
        sa.CheckConstraint("area >= 0 AND area <> 'NaN'::numeric AND workstation_count >= 0", name="ck_unit_capacity"),
        sa.CheckConstraint("jsonb_typeof(facilities) = 'object'", name="ck_unit_facilities"),
        sa.Index("ix_unit_scoped_floor", "org_id", "site_id", "floor_id"),
        sa.Index("ix_unit_scope_status", "org_id", "site_id", "status"),
    )

    floor_id: Mapped[UUID]
    code: Mapped[str] = mapped_column(sa.String(40))
    name: Mapped[str] = mapped_column(sa.String(120))
    unit_type: Mapped[str] = mapped_column(sa.String(20))
    area: Mapped[Decimal] = mapped_column(sa.Numeric(12, 2))
    workstation_count: Mapped[int] = mapped_column(server_default=sa.text("0"))
    orientation: Mapped[str | None] = mapped_column(sa.String(24))
    facilities: Mapped[dict] = mapped_column(JSONB, server_default=sa.text("'{}'::jsonb"))
    counts_for_occupancy: Mapped[bool] = mapped_column(server_default=sa.FetchedValue())
    status: Mapped[str] = mapped_column(sa.String(16), server_default=sa.text("'available'"))
