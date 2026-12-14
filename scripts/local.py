"""Desarrollo local en Windows. No usar contra una base externa."""

import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
local = root / ".local"
local.mkdir(exist_ok=True)
pg = root / "scripts/node_modules/@embedded-postgres/windows-x64/native/bin"
data = local / "postgres"
python = root / "backend/.venv/Scripts/python.exe"


def run(args, **kwargs):
    # pg_ctl starts a long-lived child. Keep it out of PowerShell and CI pipes.
    if args[0] == pg / "pg_ctl.exe" and args[-1] == "start":
        with (local / "pg_ctl.log").open("ab") as output:
            subprocess.run(
                args,
                check=True,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=output,
                **kwargs,
            )
        return
    subprocess.run(args, check=True, **kwargs)


def live(port):
    with socket.socket() as s:
        s.settimeout(0.25)
        return s.connect_ex(("127.0.0.1", port)) == 0


def setup():
    for key in (
        "STAGE",
        "WEBHOOK_KEY",
        "WEBHOOK_SECRET",
        "BUCKET",
        "DATABASE_SECRET",
        "ADMIN_SECRET",
        "AWS_LAMBDA_FUNCTION_NAME",
    ):
        os.environ.pop(key, None)
    for d in ["web", "scripts"]:
        if not (root / d / "node_modules").exists():
            run(["npm.cmd", "ci"], cwd=root / d)
    run(["uv", "sync", "--frozen"], cwd=root / "backend")
    for user in ["postgres", "turno_runtime"]:
        path = local / user
        if user == "postgres":
            path = local / "owner-password"
        if not path.exists():
            path.write_text(secrets.token_hex(32))
        os.environ["ADMIN_URL" if user == "postgres" else "DATABASE_URL"] = (
            f"postgresql://{user}:{path.read_text()}@127.0.0.1:55439/postgres"
        )
    os.environ.update(
        TURNO_DEMO="1",
        RUNTIME_PASSWORD=(local / "turno_runtime").read_text(),
        NEXT_PUBLIC_DEMO="1",
        NEXT_PUBLIC_API="http://127.0.0.1:8010",
        NEXT_TELEMETRY_DISABLED="1",
        PYTHONUTF8="1",
    )
    if not (data / "PG_VERSION").exists():
        run(
            [
                pg / "initdb.exe",
                "-D",
                data,
                "-A",
                "scram-sha-256",
                "-U",
                "postgres",
                "--locale=C",
                "-E",
                "UTF8",
                "--pwfile",
                local / "owner-password",
            ]
        )
    if not live(55439):
        run(
            [
                pg / "pg_ctl.exe",
                "-D",
                data,
                "-l",
                local / "db.log",
                "-o",
                "-h 127.0.0.1 -p 55439",
                "-w",
                "start",
            ]
        )
    run([python, "-m", "app.db"], cwd=root / "backend")


def launch(name, args, folder):
    with (local / (name + ".log")).open("ab") as log:
        p = subprocess.Popen(
            args,
            cwd=root / folder,
            stdout=log,
            stderr=log,
            stdin=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        (local / (name + ".pid")).write_text(str(p.pid))


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "start"
    if (
        mode == "stop"
        and Path(sys.executable).resolve() != python.resolve()
        and python.exists()
    ):
        sys.exit(subprocess.call([python, __file__, "stop"]))
    if mode == "stop":
        for name in ["api", "web", "jobs"]:
            pid = local / (name + ".pid")
            if pid.exists():
                import psutil

                try:
                    proc = psutil.Process(int(pid.read_text()))
                    if Path(proc.cwd()).resolve() in (
                        root / "web",
                        root / "backend",
                    ) and any(
                        a in " ".join(proc.cmdline())
                        for a in ("uvicorn", "app.jobs", "next/dist")
                    ):
                        for child in proc.children(recursive=True):
                            child.terminate()
                        proc.terminate()
                except psutil.NoSuchProcess:
                    pass
                pid.unlink()
        # The Windows venv redirector can leave a child with a different PID.
        import psutil

        for proc in psutil.process_iter(["name"]):
            if proc.info["name"] != "python.exe":
                continue
            try:
                if Path(proc.cwd()).resolve() == root / "backend" and proc.cmdline()[
                    1:
                ] in (
                    ["-m", "app.jobs"],
                    ["-m", "uvicorn", "app.main:app", "--port", "8010"],
                ):
                    proc.terminate()
                    proc.wait(timeout=6)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        if (data / "postmaster.pid").exists():
            run([pg / "pg_ctl.exe", "-D", data, "-w", "stop"])
        sys.exit()
    setup()
    if mode == "test":
        run([python, "-m", "pytest", "-q"], cwd=root / "backend")
    if mode == "start":
        for k in ("ADMIN_URL", "RUNTIME_PASSWORD"):
            os.environ.pop(k)
        if not live(8010):
            launch(
                "api",
                [python, "-m", "uvicorn", "app.main:app", "--port", "8010"],
                "backend",
            )
            launch("jobs", [python, "-m", "app.jobs"], "backend")
        if not live(3000):
            launch(
                "web",
                ["node", "node_modules/next/dist/bin/next", "dev", "-H", "127.0.0.1"],
                "web",
            )
        for _ in range(100):
            if live(3000) and live(8010):
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("Revisar los registros en .local")
        print("http://127.0.0.1:3000")
