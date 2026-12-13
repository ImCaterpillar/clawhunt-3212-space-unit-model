"""Run a proof command against a private temporary PostgreSQL 16 instance on this host."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from sqlalchemy import URL

OWNER = "space_model_fixture"


def fixture_database():
    """Allow destructive migration tests only in this launcher's empty local cluster."""
    from sqlalchemy import create_engine, inspect, text

    raw = os.environ.get("FIXTURE_PG_SOCKET", "")
    socket = Path(raw)
    if (socket.parent != Path("/tmp") or not socket.name.startswith("ch3212-")
            or socket.is_symlink() or not socket.is_dir() or socket.stat().st_mode & 0o077):
        raise RuntimeError("Run integration tests through local_postgres.py")
    expected = URL.create("postgresql+psycopg", username=OWNER, database="postgres",
                          query={"host": raw})
    if os.environ.get("SPACE_MODEL_DATABASE_URL") != expected.render_as_string():
        raise RuntimeError("Refusing a database other than the test instance")
    engine = create_engine(expected, hide_parameters=True)
    try:
        with engine.connect() as db:
            actual = db.scalar(text("SHOW data_directory"))
            if (Path(actual).resolve() != (socket / "database").resolve()
                    or db.scalar(text("SHOW listen_addresses")) != ""
                    or inspect(db).get_table_names()):
                raise RuntimeError("Expected a private, empty, Unix-only PostgreSQL cluster")
    except Exception:
        engine.dispose()
        raise
    return engine


def main():
    pg_bin = Path(os.environ["PG_BIN"]).resolve(strict=True)

    def pg(program, *args, **settings):
        return subprocess.run(
            [str(pg_bin / program), *map(str, args)], check=True, timeout=40, **settings
        )

    version = pg("postgres", "--version", capture_output=True, text=True).stdout.strip()
    if "(PostgreSQL) 16." not in version:
        raise RuntimeError("Set PG_BIN to the PostgreSQL 16 bin directory")
    print(version, flush=True)
    with TemporaryDirectory(prefix="ch3212-", dir="/tmp") as entry:
        folder = Path(entry)
        data = folder / "database"
        pg("initdb", "-D", data, "-A", "trust", "-U", OWNER,
           "--encoding=UTF8", "--locale", os.environ.get("SPACE_PG_LOCALE", "en_US.UTF-8"),
           "--no-sync", stdout=subprocess.DEVNULL)
        pg("pg_ctl", "-D", data, "-l", folder / "postgres.log", "-s", "-w", "-o",
           f"-c listen_addresses='' -c unix_socket_directories={folder} -c unix_socket_permissions=0700", "start")
        try:
            env = os.environ | {
                "PYTHONDONTWRITEBYTECODE": "1",
                "FIXTURE_PG_SOCKET": str(folder),
                "SPACE_MODEL_DATABASE_URL": URL.create(
                    "postgresql+psycopg", username=OWNER, database="postgres", query={"host": str(folder)}
                ).render_as_string(),
            }
            return subprocess.run([sys.executable, *sys.argv[1:]], env=env, timeout=150).returncode
        finally:
            pg("pg_ctl", "-D", data, "-m", "fast", "-w", "-s", "stop")


if __name__ == "__main__":
    raise SystemExit(main())
