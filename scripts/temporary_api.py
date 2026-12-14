"""Base y proceso exclusivos de la comprobación. No admite destinos externos."""

import os
import subprocess
import time
from contextlib import contextmanager
from uuid import uuid4

import psutil
import psycopg
from local import live, python, root, run, setup


@contextmanager
def temporary_api(port):
    if port not in (8011, 8012) or live(port):
        raise RuntimeError(f"Puerto de prueba {port} ocupado")
    setup()
    name = "check_" + uuid4().hex
    env = os.environ.copy()
    with psycopg.connect(os.environ["ADMIN_URL"], autocommit=True) as c:
        c.execute("create database " + name)
        try:
            for key in ("ADMIN_URL", "DATABASE_URL"):
                env[key] = env[key].rsplit("/", 1)[0] + "/" + name
            run([python, "-m", "app.db"], cwd=root / "backend", env=env)
            for key in ("ADMIN_URL", "RUNTIME_PASSWORD"):
                env.pop(key, None)
            api = subprocess.Popen(
                [
                    python,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--no-access-log",
                ],
                cwd=root / "backend",
                env=env,
                stdout=subprocess.DEVNULL,
            )
            try:
                for _ in range(100):
                    if api.poll() is not None:
                        raise RuntimeError("No arrancó la API temporal")
                    if live(port):
                        break
                    time.sleep(0.2)
                else:
                    raise RuntimeError("Tiempo de espera agotado")
                yield env["DATABASE_URL"]
            finally:
                if api.poll() is None:
                    process = psutil.Process(api.pid)
                    for child in process.children(recursive=True):
                        try:
                            child.terminate()
                        except psutil.NoSuchProcess:
                            pass
                    api.terminate()
                    api.wait(timeout=10)
        finally:
            c.execute("drop database " + name + " with (force)")
