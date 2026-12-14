import json
import os
from functools import lru_cache
from pathlib import Path

import psycopg
from fastapi import HTTPException
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[1]
DEMO = (
    os.getenv("TURNO_DEMO") == "1"
    and not os.getenv("AWS_LAMBDA_FUNCTION_NAME")
    and "@127.0.0.1:55439/" in os.getenv("DATABASE_URL", "")
    and not os.getenv("STAGE")
)


def secret(key):
    import time

    return _secret(key, int(time.monotonic() // 300))


@lru_cache(maxsize=8)
def _secret(key, window):
    import boto3

    return json.loads(
        boto3.client("secretsmanager").get_secret_value(SecretId=key)["SecretString"]
    )


def db(admin=False):
    key = "ADMIN" if admin else "DATABASE"
    opts = {
        "row_factory": dict_row,
        "connect_timeout": 6,
        "options": "-c timezone=UTC -c lock_timeout=5000 -c statement_timeout=15000 -c idle_in_transaction_session_timeout=30000",
    }
    if os.getenv(key + "_URL"):
        return psycopg.connect(os.environ[key + "_URL"], **opts)
    if os.getenv(key + "_SECRET"):
        creds = secret(os.environ[key + "_SECRET"])
        return psycopg.connect(
            host=os.environ["DB_HOST"],
            dbname="turno",
            user=creds["username"],
            password=creds["password"],
            sslmode="verify-full",
            sslrootcert=os.environ["RDS_CA"],
            **opts,
        )
    raise RuntimeError("Falta configurar la conexión a PostgreSQL")


def scope(c, tid):
    c.execute("SELECT set_config('app.tenant_id',%s,true)", (str(tid),))


def tenant(c, tid, write=False, lock=False):
    scope(c, tid)
    t = c.execute(
        "select *, (now() at time zone zone)::date as today from tenants where id=%s"
        + (" for update" if lock else " for share"),
        (tid,),
    ).fetchone()
    if not t:
        raise HTTPException(404, "Empresa inexistente")
    if write and (
        t["status"] in ("SUSPENDED", "CANCELLED")
        or (t["today"] - t["paid_until"]).days >= t["grace_days"]
    ):
        raise HTTPException(403, "Suscripción suspendida")
    return t


def audit(c, tid, sub, action, **detail):
    c.execute(
        "insert into audit(tenant_id,actor,action,detail) values (%s,%s,%s,%s)",
        (tid, sub, action, Jsonb(detail)),
    )


def migrate():
    with db(True) as c:
        c.execute("select pg_advisory_xact_lock(873285)")
        if not c.execute(
            "select 1 from pg_roles where rolname='turno_runtime'"
        ).fetchone():
            c.execute("CREATE ROLE turno_runtime LOGIN")
        role = c.execute(
            "select rolsuper,rolbypassrls from pg_roles where rolname='turno_runtime'"
        ).fetchone()
        if role["rolsuper"] or role["rolbypassrls"]:
            raise RuntimeError("Rol de ejecución con privilegios excesivos")
        password = (
            secret(os.environ["DATABASE_SECRET"])["password"]
            if os.getenv("DATABASE_SECRET")
            else os.environ["RUNTIME_PASSWORD"]
        )
        c.execute(
            sql.SQL("ALTER ROLE turno_runtime PASSWORD {}").format(
                sql.Literal(password)
            )
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY)"
        )
        for path in sorted((ROOT / "migrations").glob("*.sql")):
            if not c.execute(
                "select 1 from schema_migrations where name=%s", (path.name,)
            ).fetchone():
                c.execute(path.read_text(encoding="utf-8"))
                if not DEMO and path.name == "001_initial.sql":
                    c.execute("delete from plans")
                c.execute("insert into schema_migrations values (%s)", (path.name,))
    return {"ok": True}


def seed():
    if not DEMO:
        raise RuntimeError("Solo disponible para desarrollo local")
    with db() as c:
        if c.execute("select 1 from tenants").fetchone():
            return
        for name, admin, names in [
            (
                "Estudio Nativa",
                "negocio",
                ["Sofía Reyes", "Martín Silva", "Camila Ríos"],
            ),
            ("Casa Norte", "norte", ["Clara Vera"]),
        ]:
            tid = c.execute(
                """insert into tenants(name,zone,plan_id,paid_until,anchor_day)
            values (%s,'America/Santiago',1,current_date+30,extract(day from current_date+30)) returning id""",
                (name,),
            ).fetchone()["id"]
            scope(c, tid)
            c.execute(
                "insert into members(tenant_id,subject) values (%s,%s)", (tid, admin)
            )
            for n in names:
                c.execute(
                    """insert into resources(tenant_id,name,days,opens,closes)
                values (%s,%s,'{0,1,2,3,4,5,6}','09:00','19:00')""",
                    (tid, n),
                )
            for n, d, p in [
                ("Corte de cabello", 45, 18000),
                ("Coloración", 90, 42000),
                ("Peinado", 30, 15000),
                ("Tratamiento capilar", 60, 24000),
            ]:
                c.execute(
                    "insert into services(tenant_id,name,duration,price) values (%s,%s,%s,%s)",
                    (tid, n, d, p),
                )


def handler(event, context):
    if "RequestType" not in event:
        return migrate()
    if event["RequestType"] != "Delete":
        migrate()
    return {"PhysicalResourceId": event.get("PhysicalResourceId", "turno-schema")}


if __name__ == "__main__":
    migrate()
    if DEMO:
        seed()
