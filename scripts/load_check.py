"""Trabajo mixto, durante un minuto, sobre una API propia efímera."""

import asyncio
import json
import math
import time
from collections import defaultdict
from datetime import date, timedelta

import httpx
import psycopg
from local import local
from temporary_api import temporary_api


def populate(url):
    with psycopg.connect(url) as c:
        c.execute("select set_config('app.tenant_id','1',true)")
        c.execute("""insert into appointments(tenant_id,customer,client_name,resource_id,service_id,start_at,end_at,occupied,
            hold_expires_at,status,service_name,quoted_price)
            select 1,case when n%3=0 then 'cliente' else 'otro' end,'Persona '||n,1,1,at,at+interval '45 minutes',
            tstzrange(at,at+interval '45 minutes'),at-interval '1 hour',case when n>0 then 'CONFIRMED' else 'COMPLETED' end,'Corte',18000
            from (select n,now()+n*interval '1 hour' as at from generate_series(-9900,99) n) sample""")
        c.execute("""insert into tenants(name,zone,plan_id,paid_until,anchor_day)
            select 'Empresa '||n,'America/Santiago',1,current_date+30,15 from generate_series(3,100) n""")


async def exercise():
    results = defaultdict(list)
    errors = []
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8012", timeout=8, trust_env=False
    ) as api:
        companies = (await api.get("/companies")).json()
        day = str(date.fromisoformat(companies[0]["today"]) + timedelta(days=10))
        agenda = "/companies/1/appointments/search"
        cases = [
            ("agenda", agenda, "negocio", {"manage": True}),
            ("historial", agenda, "negocio", {"manage": True, "section": "history"}),
            ("mis_citas", agenda, "cliente", {}),
            ("identidad", "/me", "negocio", None),
            (
                "horarios",
                "/companies/1/slots?resource_id=1&service_id=1&day=" + day,
                "cliente",
                None,
            ),
            ("suscripcion", "/companies/1/subscription", "negocio", None),
        ]
        start = time.monotonic()

        async def worker(i):
            index = i
            while time.monotonic() - start < 60:
                key, path, user, body = cases[index % len(cases)]
                before = time.monotonic()
                try:
                    res = await api.request(
                        "POST" if body is not None else "GET",
                        path,
                        json=body,
                        headers={"Authorization": "Bearer " + user},
                    )
                    res.raise_for_status()
                    value = res.json()
                    if path == agenda:
                        assert len(value["items"]) == 20 and value["next"]
                    if key == "identidad":
                        assert value["owned"] == [1]
                    if key == "horarios":
                        assert value
                    results[key].append(round(1000 * (time.monotonic() - before), 2))
                except Exception as exc:
                    errors.append([key, str(exc)[:140]])
                index += 1
                await asyncio.sleep(max(0, 0.5 - (time.monotonic() - before)))

        await asyncio.gather(*(worker(i) for i in range(6)))
        elapsed = round(time.monotonic() - start, 2)

    def metrics(values):
        values = sorted(values)
        return {
            "requests": len(values),
            "p50_ms": values[math.ceil(len(values) * 0.50) - 1],
            "p95_ms": values[math.ceil(len(values) * 0.95) - 1],
            "p99_ms": values[math.ceil(len(values) * 0.99) - 1],
        }

    report = {
        "seconds": elapsed,
        "clients": 6,
        "tenants": len(companies),
        "appointments": 10000,
        "errors": len(errors),
        "first_errors": errors[:5],
        "total": metrics([n for seq in results.values() for n in seq]),
        "by_route": {k: metrics(v) for k, v in results.items()},
    }
    print(json.dumps(report, indent=2))
    (local / "load.json").write_text(json.dumps(report, indent=2))
    if errors:
        raise RuntimeError("Errores durante la prueba local")


if __name__ == "__main__":
    with temporary_api(8012) as url:
        populate(url)
        asyncio.run(exercise())
