"""Verify the ORM contract without connecting to a database."""
import pytest
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from models import Floor, SpaceUnit
from local_postgres import fixture_database


@pytest.mark.parametrize("model", [Floor, SpaceUnit])
def test_identity_scope_and_audit_fields(model):
    table = model.__table__
    assert list(table.primary_key.columns.keys()) == ["id"]
    for key in ("id", "org_id", "site_id", "created_by"):
        assert isinstance(table.c[key].type, sa.Uuid) and not table.c[key].nullable
    for key in ("created_at", "updated_at", "deleted_at"):
        assert table.c[key].type.timezone
        assert table.c[key].nullable == (key == "deleted_at")
    assert any(isinstance(c, sa.UniqueConstraint) and list(c.columns.keys()) == ["site_id", "code"]
               for c in table.constraints)


def test_unit_storage_and_default_fetch():
    columns = SpaceUnit.__table__.c
    assert isinstance(columns.facilities.type, postgresql.JSONB)
    assert isinstance(columns.counts_for_occupancy.server_default, sa.FetchedValue)
    assert not columns.counts_for_occupancy.nullable
    for col in (columns.area, Floor.__table__.c.rentable_area):
        assert (col.type.precision, col.type.scale) == (12, 2)


def test_refuse_unrelated_database(monkeypatch):
    monkeypatch.delenv("FIXTURE_PG_SOCKET", raising=False)
    with pytest.raises(RuntimeError, match="local_postgres"):
        fixture_database()
