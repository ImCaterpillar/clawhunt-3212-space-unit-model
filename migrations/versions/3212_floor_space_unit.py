"""Create floor and space_unit with tenant-scoped relationships."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "3212_floor_space_unit"
down_revision = None
branch_labels = None
depends_on = None


def business_columns():
    return (
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("org_id", sa.Uuid, nullable=False),
        sa.Column("site_id", sa.Uuid, nullable=False),
        sa.Column("created_by", sa.Uuid, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
    )


def upgrade():
    op.create_table(
        "floor", *business_columns(),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("rentable_area", sa.Numeric(12, 2), nullable=False),
        sa.CheckConstraint("rentable_area >= 0 AND rentable_area <> 'NaN'::numeric", name="ck_floor_rentable_area"),
        sa.UniqueConstraint("site_id", "code", name="uq_floor_site_code"),
        sa.UniqueConstraint("org_id", "site_id", "id", name="uq_floor_scope_id"),
    )
    op.create_table(
        "space_unit", *business_columns(),
        sa.Column("floor_id", sa.Uuid, nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("unit_type", sa.String(20), nullable=False),
        sa.Column("area", sa.Numeric(12, 2), nullable=False),
        sa.Column("workstation_count", sa.Integer, server_default=sa.text("0"), nullable=False),
        sa.Column("orientation", sa.String(24)),
        sa.Column("facilities", JSONB, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("counts_for_occupancy", sa.Boolean, nullable=False),
        sa.Column("status", sa.String(16), server_default=sa.text("'available'"), nullable=False),
        sa.ForeignKeyConstraint(["org_id", "site_id", "floor_id"], ["floor.org_id", "floor.site_id", "floor.id"], name="fk_unit_scoped_floor"),
        sa.UniqueConstraint("site_id", "code", name="uq_unit_site_code"),
        sa.CheckConstraint("unit_type IN ('private_office', 'open_area', 'meeting_room', 'talk_room', 'multi_hall', 'studio')", name="ck_unit_type"),
        sa.CheckConstraint("status IN ('available', 'reserved', 'leased', 'maintenance', 'disabled')", name="ck_unit_status"),
        sa.CheckConstraint("area >= 0 AND area <> 'NaN'::numeric AND workstation_count >= 0", name="ck_unit_capacity"),
        sa.CheckConstraint("jsonb_typeof(facilities) = 'object'", name="ck_unit_facilities"),
    )
    op.create_index("ix_unit_scoped_floor", "space_unit", ["org_id", "site_id", "floor_id"])
    op.create_index("ix_unit_scope_status", "space_unit", ["org_id", "site_id", "status"])
    op.execute("""
    CREATE FUNCTION space_unit_default_occupancy() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF NEW.counts_for_occupancy IS NULL THEN
            NEW.counts_for_occupancy := NEW.unit_type IN ('private_office', 'open_area');
        END IF;
        RETURN NEW;
    END
    $$
    """)
    op.execute("""
    CREATE TRIGGER space_unit_default_occupancy BEFORE INSERT ON space_unit
    FOR EACH ROW EXECUTE FUNCTION space_unit_default_occupancy()
    """)


def downgrade():
    op.drop_table("space_unit")
    op.execute("DROP FUNCTION space_unit_default_occupancy()")
    op.drop_table("floor")
