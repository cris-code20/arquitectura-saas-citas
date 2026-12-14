"""Ensayo local en frío. Solo datos de desarrollo de este proyecto."""

import hashlib
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import psycopg
from local import data, live, local, pg, python, root, run, setup


def fingerprint(port):
    with psycopg.connect(
        host="127.0.0.1",
        port=port,
        dbname="postgres",
        user="postgres",
        password=(local / "owner-password").read_text(),
    ) as c:
        actual = Path(c.execute("show data_directory").fetchone()[0]).resolve()
        if not actual.is_relative_to(local.resolve()):
            raise RuntimeError("Instancia externa")
        result = {}
        for (table,) in c.execute(
            "select tablename from pg_tables where schemaname='public' order by 1"
        ).fetchall():
            q = psycopg.sql.SQL("select to_jsonb(t)::text from {} t order by 1").format(
                psycopg.sql.Identifier(table)
            )
            digest = hashlib.sha256()
            count = 0
            for (row,) in c.execute(q):
                count += 1
                digest.update(row.encode())
            result[table] = [count, digest.hexdigest()]
        return result


def exercise():
    if live(55440):
        raise RuntimeError("El puerto 55440 está ocupado")
    online = live(8010) or live(3000)
    if not live(55439):
        raise RuntimeError("Inicia la demo primero")
    if data.is_symlink() or data.resolve().parent != local.resolve():
        raise RuntimeError("Directorio de datos externo")
    folder = local / "backups"
    folder.mkdir(exist_ok=True)
    archive = folder / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + ".zip")
    try:
        run([python, root / "scripts/local.py", "stop"])
        if live(55439) or (data / "postmaster.pid").exists():
            raise RuntimeError("El servidor sigue activo")
        with ZipFile(archive, "x", ZIP_DEFLATED, compresslevel=1) as target:
            for path in data.rglob("*"):
                if path.is_symlink() or path.is_junction():
                    raise RuntimeError("No se admiten tablas externas")
                target.write(path, path.relative_to(data))
        # Keep the restored cluster path short on Windows. PostgreSQL can fail to
        # start when CI checkout and temporary directory paths approach MAX_PATH.
        with tempfile.TemporaryDirectory(prefix="turno-restore-") as directory:
            with ZipFile(archive) as source:
                source.extractall(directory)

            def isolated(path, port):
                run(
                    [
                        pg / "pg_ctl.exe",
                        "-D",
                        path,
                        "-l",
                        local / "recovery.log",
                        "-o",
                        f"-h 127.0.0.1 -p {port}",
                        "-w",
                        "start",
                    ]
                )
                try:
                    return fingerprint(port)
                finally:
                    run([pg / "pg_ctl.exe", "-D", path, "-w", "stop"])

            original = isolated(data, 55439)
            restored = isolated(directory, 55440)
            if original != restored:
                raise RuntimeError("La restauración difiere del original")
            archive.with_suffix(".json").write_text(json.dumps(original, indent=2))
            print(
                f"Restauración verificada. {len(original)} tablas, {sum(x[0] for x in original.values())} filas. {archive.name}"
            )
    finally:
        if online:
            run([python, root / "scripts/local.py", "start"])
        else:
            setup()


if __name__ == "__main__":
    exercise()
