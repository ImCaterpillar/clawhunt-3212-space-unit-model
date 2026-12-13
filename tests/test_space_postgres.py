from decimal import Decimal
from local_postgres import fixture_database
from pathlib import Path
import subprocess
import sys
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from models import Floor, SpaceUnit


ORG = UUID(int=1)
SITE_A = UUID(int=20)
SITE_B = UUID(int=21)
ACTOR = UUID(int=30)
ROOT = Path(__file__).resolve().parents[1]


def migrate(*args):
    print("alembic", *args, flush=True)
    subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, check=True)


@pytest.fixture(scope="module")
def engine():
    engine = fixture_database()
    yield engine
    engine.dispose()


def test_migration_up_down_up_without_model_drift(engine):
    migrate("upgrade", "head")
    assert {"floor", "space_unit"} <= set(sa.inspect(engine).get_table_names())
    with engine.begin() as connection:
        connection.execute(sa.text("CREATE TABLE unrelated_probe (n integer)"))
        connection.execute(sa.text("INSERT INTO unrelated_probe VALUES (37)"))
    migrate("check")  # do not propose dropping an unrelated host table
    migrate("downgrade", "-1")
    with engine.begin() as connection:
        assert connection.scalar(sa.text("SELECT n FROM unrelated_probe")) == 37
        connection.execute(sa.text("DROP TABLE unrelated_probe"))
    assert not ({"floor", "space_unit"} & set(sa.inspect(engine).get_table_names()))
    with engine.connect() as connection:
        assert connection.scalar(sa.text("SELECT to_regprocedure('space_unit_default_occupancy()')")) is None
    migrate("upgrade", "head")
    migrate("check")
    with engine.connect() as connection:
        assert connection.scalar(sa.text("SELECT to_regprocedure('space_unit_default_occupancy()')")) is not None


@pytest.fixture
def db(engine):
    migrate("upgrade", "head")
    with engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


def floor(db, *, site=SITE_A, code="F-02"):
    return db.scalar(sa.insert(Floor).values(
        id=uuid4(), org_id=ORG, site_id=site, created_by=ACTOR, code=code,
        name="虚构二层", rentable_area=Decimal("780.25"),
    ).returning(Floor.id))


def unit(db, floor_id, *, site=SITE_A, code="U-02", unit_type="private_office", **extra):
    payload = dict(id=uuid4(), org_id=ORG, site_id=site, created_by=ACTOR, floor_id=floor_id,
                   code=code, name="虚构空间", unit_type=unit_type, area=Decimal("18.50"))
    return db.execute(sa.insert(SpaceUnit).values(payload | extra).returning(
        SpaceUnit.id, SpaceUnit.counts_for_occupancy, SpaceUnit.status, SpaceUnit.facilities,
    )).one()


def rejected(db, sqlstate, name, action):
    with pytest.raises(IntegrityError) as failure, db.begin_nested():
        action()
    assert failure.value.orig.sqlstate == sqlstate
    assert failure.value.orig.diag.constraint_name == name
    print(name, sqlstate)


def test_default_matrix_is_enforced_on_direct_inserts(db):
    floor_id = floor(db)
    expected = {"meeting_room": False, "talk_room": False, "multi_hall": False, "studio": False,
                "private_office": True, "open_area": True}
    actual = {kind: unit(db, floor_id, code=f"U-{n}", unit_type=kind).counts_for_occupancy
              for n, kind in enumerate(expected)}
    assert actual == expected
    print("occupancy defaults", actual)


def test_explicit_override_facilities_and_five_states_round_trip(db):
    floor_id = floor(db)
    states = ("available", "reserved", "leased", "maintenance", "disabled")
    for index, status in enumerate(states):
        record = unit(db, floor_id, code=f"U-{index}", unit_type="meeting_room", status=status,
                      orientation="south", workstation_count=2, facilities={"monitor": 1, "accessible": True},
                      counts_for_occupancy=True)
        assert record.status == status and record.counts_for_occupancy is True
        assert record.facilities == {"monitor": 1, "accessible": True}
    ordinary = unit(db, floor_id)
    assert ordinary.status == "available" and ordinary.facilities == {}
    print("round-tripped states", states)


def test_floor_and_unit_codes_unique_per_site(db):
    first = floor(db)
    second = floor(db, site=SITE_B)
    rejected(db, "23505", "uq_floor_site_code", lambda: floor(db))
    unit(db, first)
    rejected(db, "23505", "uq_unit_site_code", lambda: unit(db, first))
    unit(db, second, site=SITE_B)
    print("same codes in another site accepted for both tables")


def test_scoped_foreign_key_and_domain_constraints(db):
    floor_id = floor(db)
    rejected(db, "23503", "fk_unit_scoped_floor", lambda: unit(db, floor_id, site=SITE_B))
    rejected(db, "23503", "fk_unit_scoped_floor", lambda: unit(db, floor_id, org_id=UUID(int=2)))
    rejected(db, "23514", "ck_unit_type", lambda: unit(db, floor_id, unit_type="unknown"))
    rejected(db, "23514", "ck_unit_status", lambda: unit(db, floor_id, status="unknown"))
    rejected(db, "23514", "ck_unit_capacity", lambda: unit(db, floor_id, workstation_count=-1))
    rejected(db, "23514", "ck_unit_facilities", lambda: unit(db, floor_id, facilities=["invalid"]))


def test_orm_flush_resolves_database_defaults_for_mixed_batch(db):
    from sqlalchemy.orm import Session
    location = floor(db)
    truth = {"meeting_room": False, "talk_room": False, "studio": False,
             "multi_hall": False, "private_office": True, "open_area": True}
    with Session(bind=db, join_transaction_mode="create_savepoint") as session:
        rows = [SpaceUnit(org_id=ORG, site_id=SITE_A, created_by=ACTOR, floor_id=location,
                          code=f"B-{i}", name="虚构单元", unit_type=kind, area=Decimal("0.00"))
                for i, kind in enumerate(truth)]
        session.add_all(rows)
        session.flush()
        assert {r.unit_type: r.counts_for_occupancy for r in rows} == truth
        assert len({r.id for r in rows}) == 6
        assert all(r.created_at.tzinfo and r.updated_at.tzinfo and r.workstation_count == 0
                   and r.status == "available" and r.facilities == {} for r in rows)
        session.expire_all()
        assert {r.unit_type: r.counts_for_occupancy for r in rows} == truth
    print("ORM mixed insert + refresh", truth)


def test_number_unique_across_floors_even_after_soft_delete(db):
    old = floor(db)
    new = floor(db, code="F-03")
    existing = unit(db, old, unit_type="open_area", counts_for_occupancy=False)
    assert existing.counts_for_occupancy is False
    rejected(db, "23505", "uq_unit_site_code", lambda: unit(db, new))
    db.execute(sa.update(SpaceUnit).where(SpaceUnit.id == existing.id).values(deleted_at=sa.func.now()))
    db.execute(sa.update(Floor).where(Floor.id == old).values(deleted_at=sa.func.now()))
    rejected(db, "23505", "uq_unit_site_code", lambda: unit(db, new))
    rejected(db, "23505", "uq_floor_site_code", lambda: floor(db))


def test_areas_are_exact_nonnegative_decimals(db):
    location = floor(db)
    rejected(db, "23514", "ck_floor_rentable_area", lambda: db.execute(
        sa.update(Floor).where(Floor.id == location).values(rentable_area=Decimal("-0.01"))))
    rejected(db, "23514", "ck_unit_capacity", lambda: unit(db, location, area=Decimal("-0.01")))
    row = unit(db, location, area=Decimal("0.01"), orientation="东南", workstation_count=3)
    saved = db.execute(sa.select(SpaceUnit.area, SpaceUnit.orientation, SpaceUnit.workstation_count)
                       .where(SpaceUnit.id == row.id)).one()
    assert tuple(saved) == (Decimal("0.01"), "东南", 3)


def test_catalog_and_copy_defaults(db):
    inspect = sa.inspect(db)
    public = {"id", "org_id", "site_id", "created_at", "created_by", "updated_at", "deleted_at"}
    floor_cols = public | {"code", "name", "rentable_area"}
    unit_cols = public | {"floor_id", "code", "name", "unit_type", "area", "workstation_count",
                          "orientation", "facilities", "counts_for_occupancy", "status"}
    for table, fields in (("floor", floor_cols), ("space_unit", unit_cols)):
        columns = {col["name"]: col for col in inspect.get_columns(table)}
        assert set(columns) == fields
        assert all(isinstance(columns[k]["type"], sa.Uuid) for k in ("id", "org_id", "site_id", "created_by"))
        assert {key for key, col in columns.items() if col["nullable"]} == fields & {"deleted_at", "orientation"}
        assert inspect.get_pk_constraint(table)["constrained_columns"] == ["id"]
    location = floor(db)
    kinds = ("private_office", "open_area", "meeting_room", "talk_room", "multi_hall", "studio")
    with db.connection.driver_connection.cursor() as cur:
        with cur.copy("COPY space_unit (id, org_id, site_id, created_by, floor_id, code, name, unit_type, area) FROM STDIN") as out:
            for i, kind in enumerate(kinds):
                out.write_row((uuid4(), ORG, SITE_A, ACTOR, location, f"CP-{i}", "虚构批量空间", kind, Decimal("1.25")))
    flags = db.scalars(sa.select(SpaceUnit.counts_for_occupancy).order_by(SpaceUnit.code)).all()
    assert flags == [True, True, False, False, False, False]
    print("catalog audit + COPY six defaults", flags)


def test_no_nonfinite_area(db):
    location = floor(db)
    rejected(db, "23514", "ck_floor_rentable_area", lambda: db.execute(
        sa.update(Floor).where(Floor.id == location).values(rentable_area=Decimal("NaN"))))
    rejected(db, "23514", "ck_unit_capacity", lambda: unit(db, location, area=Decimal("NaN")))


def test_competing_writers_cannot_commit_duplicate_floor(engine):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    migrate("upgrade", "head")
    site = uuid4()
    ready = Barrier(2)

    def store(_):
        try:
            with engine.begin() as conn:
                ready.wait(timeout=6)
                floor(conn, site=site, code="RACE")
            return "committed"
        except IntegrityError as err:
            return err.orig.sqlstate

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(store, [1, 2])) == ["23505", "committed"]
    with engine.begin() as conn:
        assert conn.scalar(sa.select(sa.func.count()).select_from(Floor).where(Floor.site_id == site)) == 1
        conn.execute(sa.delete(Floor).where(Floor.site_id == site))
    print("concurrent number collision: exactly one committed, one 23505")
