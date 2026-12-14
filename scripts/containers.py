"""Comprueba las imágenes de Linux sin acceso a servicios externos desde los contenedores."""

import os
import secrets
import subprocess
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
network = "turno-" + secrets.token_hex(5)
server = network + "-postgres"
owner = secrets.token_hex(24)
runtime = secrets.token_hex(24)
env = {
    **os.environ,
    "POSTGRES_PASSWORD": owner,
    "RUNTIME_PASSWORD": runtime,
    "ADMIN_URL": f"postgresql://postgres:{owner}@{server}:5432/turno",
    "DATABASE_URL": f"postgresql://turno_runtime:{runtime}@{server}:5432/turno",
}


def docker(*args, check=True):
    return subprocess.run(
        ["docker", *args], env=env, check=check, cwd=root, timeout=480
    )


for stage in ["api", "tasks"]:
    docker(
        "build",
        "--provenance=false",
        "--target",
        stage,
        "-t",
        "turno-" + stage + ":local",
        "backend",
    )
docker("network", "create", "--internal", network)
try:
    docker(
        "run",
        "--rm",
        "-d",
        "--network",
        network,
        "--name",
        server,
        "-e",
        "POSTGRES_PASSWORD",
        "-e",
        "POSTGRES_DB=turno",
        "postgres:17-alpine",
    )
    for _ in range(45):
        if not docker(
            "exec",
            server,
            "pg_isready",
            "-h",
            "127.0.0.1",
            "-U",
            "postgres",
            "-d",
            "turno",
            check=False,
        ).returncode:
            break
        time.sleep(1)
    else:
        raise RuntimeError("PostgreSQL no disponible")
    base = [
        "run",
        "--rm",
        "--network",
        network,
        "--entrypoint",
        "python",
        "-e",
        "STAGE=staging",
        "-e",
        "DATABASE_URL",
        "-e",
        "AWS_EC2_METADATA_DISABLED=true",
    ]
    docker(
        *base,
        "-e",
        "ADMIN_URL",
        "-e",
        "RUNTIME_PASSWORD",
        "turno-tasks:local",
        "-c",
        """
from app.db import handler,db
from app.jobs import worker
for action in ['Create','Update','Delete']:
    assert handler({'RequestType':action},None)['PhysicalResourceId']=='turno-schema'
with db() as c:
    assert not c.execute('select * from plans').fetchall()
    assert not c.execute('select * from tenants').fetchall()
assert worker({'Records':[]},None)=={'batchItemFailures':[]}
print('Migración repetible y sin datos de demostración')
""",
    )
    docker(
        *base,
        "-e",
        "TURNO_DEMO=1",
        "turno-api:local",
        "-c",
        """
from fastapi.testclient import TestClient
from app.main import app
from app.db import db
client=TestClient(app)
assert client.get('/health').json()=={'ok':True,'demo':False}
assert client.get('/companies').json()==[]
assert client.get('/admin',headers={'Authorization':'Bearer super'}).status_code==401
assert client.get('/docs').status_code==404
with db() as c:
    assert not c.execute("select rolsuper or rolbypassrls as unsafe from pg_roles where rolname=current_user").fetchone()['unsafe']
print('API Linux y rol de ejecución verificados')
""",
    )
finally:
    docker("stop", server, check=False)
    docker("network", "rm", network, check=False)
