import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import jobs
from app.db import DEMO, db, migrate, scope, seed
from app.main import app

client = TestClient(app)
company = "/companies/1"


def headers(user="cliente", key=None):
    return {
        "Authorization": "Bearer " + user,
        "Idempotency-Key": key or str(uuid.uuid4()),
    }


def day(n):
    return str(
        date.fromisoformat(client.get("/companies").json()[0]["today"])
        + timedelta(days=n)
    )


def body(n):
    at = client.get(
        company + "/slots", params={"resource_id": 1, "service_id": 1, "day": day(n)}
    ).json()[0]
    return {"resource_id": 1, "service_id": 1, "start_at": at, "client_name": "Ada"}


@pytest.fixture(scope="module", autouse=True)
def isolated():
    assert DEMO and "@127.0.0.1:55439/postgres" in os.environ["ADMIN_URL"]
    name = "test_" + uuid.uuid4().hex
    urls = {k: os.environ[k] for k in ("ADMIN_URL", "DATABASE_URL")}
    with psycopg.connect(urls["ADMIN_URL"], autocommit=True) as admin:
        admin.execute("create database " + name)
        try:
            for k, url in urls.items():
                os.environ[k] = url.rsplit("/", 1)[0] + "/" + name
            migrate()
            seed()
            yield
        finally:
            os.environ.update(urls)
            admin.execute("drop database " + name + " with (force)")


def test_isolation():
    assert client.get(company + "/appointments").status_code == 401
    assert (
        client.get(
            company + "/appointments?manage=true", headers=headers("norte")
        ).status_code
        == 403
    )
    assert client.get("/admin", headers=headers("negocio")).status_code == 403
    with db() as c:
        assert not c.execute("select * from resources").fetchall()
        scope(c, 1)
        assert len(c.execute("select * from resources").fetchall()) == 3
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("insert into members(tenant_id,subject) values(2,'cliente')")
        c.rollback()
        assert not c.execute("select * from members").fetchall()


def test_race_and_replay():
    payload = body(1)
    path = company + "/appointments"

    def create(user):
        return client.post(path, headers=headers(user, "abc"), json=payload)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(create, ["cliente", "otro"]))
    assert sorted(r.status_code for r in results) == [201, 409]
    winner = next(i for i, r in enumerate(results) if r.status_code == 201)
    a = results[winner].json()
    assert create(["cliente", "otro"][winner]).json() == a
    assert not client.get(path, headers=headers(["otro", "cliente"][winner])).json()
    url = path + "/" + str(a["id"])
    assert (
        client.patch(
            url, headers=headers("norte"), json={"action": "CANCELLED", "version": 1}
        ).status_code
        == 404
    )
    assert (
        client.patch(
            url, headers=headers("negocio"), json={"action": "CONFIRMED", "version": 1}
        ).status_code
        == 200
    )
    assert (
        client.patch(
            url,
            headers=headers("negocio"),
            json={
                "action": "RESCHEDULE",
                "version": 2,
                "start_at": body(2)["start_at"],
            },
        ).status_code
        == 200
    )
    assert (
        client.patch(
            url, headers=headers("negocio"), json={"action": "CANCELLED", "version": 3}
        ).status_code
        == 200
    )
    assert body(1) == payload
    jobs.run()
    with db() as c:
        scope(c, 1)
        eid = c.execute(
            "select id from outbox where kind='REMINDER' limit 1"
        ).fetchone()["id"]
    for _ in range(2):
        jobs.deliver(1, eid)
    with db() as c:
        scope(c, 1)
        assert c.execute(
            "select outcome from deliveries where event_id=%s", (eid,)
        ).fetchall() == [{"outcome": "SKIPPED"}]


def test_expiry():
    path = company + "/appointments"
    payload = body(3)
    a = client.post(path, json=payload, headers=headers()).json()
    with db() as c:
        scope(c, 1)
        c.execute(
            "update appointments set hold_expires_at=now() where id=%s", (a["id"],)
        )
    assert (
        client.patch(
            path + "/" + str(a["id"]),
            headers=headers("negocio"),
            json={"action": "CONFIRMED", "version": 1},
        ).status_code
        == 409
    )
    assert client.post(path, json=payload, headers=headers()).status_code == 201


def test_manual_transfer():
    url = "/admin/1/payments"
    body = {
        "bank": "Banco Demo",
        "reference": "OP-2026",
        "paid_on": day(0),
        "amount": 5000,
    }
    assert client.post("/webhooks/payments/1", json=body).status_code == 404
    assert client.post(url, headers=headers("negocio"), json=body).status_code == 403

    def pay(payload):
        return client.post(url, headers=headers("super"), json=payload)

    def ledger():
        return client.get("/admin/1/ledger", headers=headers("super")).json()

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(pay, [body] * 4))
    assert all(r.status_code == 200 for r in results)
    assert len({r.json()["id"] for r in results}) == 1
    assert ledger()["balance"]["next_amount"] == 9990
    assert pay({**body, "amount": 4000}).status_code == 409
    assert pay({**body, "paid_on": day(1)}).status_code == 422
    assert (
        client.post(
            "/admin/2/payments", headers=headers("super"), json=body
        ).status_code
        == 409
    )
    second = pay({**body, "reference": "OP-2027", "amount": 24980}).json()
    report = ledger()
    assert len(report["payments"]) == 2 and len(report["periods"]) == 3
    assert sum(x["amount"] for x in report["periods"]) == 29980
    assert report["balance"]["partial"] == 0
    path = url + "/" + str(second["id"]) + "/reverse"
    assert (
        client.post(
            path, headers=headers("super"), json={"reason": "Operación mal imputada"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            path, headers=headers("super"), json={"reason": "Repetición"}
        ).status_code
        == 409
    )
    report = ledger()
    assert report["balance"]["partial"] == 5000
    assert report["payments"][0]["reversed_by"] == "super"
    assert [x["action"] for x in report["audit"]].count("PAYMENT") == 2
    assert report["audit"][0]["action"] == "REVERSAL"
    with db() as c:
        scope(c, 1)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("update allocations set amount=1")
        c.rollback()


def test_debt_and_anchor():
    with db() as c:
        c.execute(
            "update tenants set paid_until='2024-01-31',anchor_day=31,status='SUSPENDED' where id=2"
        )
    info = client.get("/admin/2/ledger", headers=headers("super")).json()
    assert info["balance"]["due"] >= 29980
    payment = client.post(
        "/admin/2/payments",
        headers=headers("super"),
        json={
            "bank": "Nativa",
            "paid_on": day(0),
            "reference": "FIN-MES",
            "amount": 29980,
        },
    )
    assert payment.status_code == 200
    info = client.get("/admin/2/ledger", headers=headers("super")).json()
    assert [p["ends"] for p in info["periods"]] == ["2024-02-29", "2024-03-31"]
    with db() as c:
        c.execute(
            "update tenants set paid_until=current_date+30,status='ACTIVE' where id=2"
        )


def test_company_and_schedule():
    admin = headers("super")
    company_data = {
        "name": "Estudio de prueba",
        "admin": "negocio",
        "plan_id": 1,
        "hold_minutes": 10,
    }
    tid = client.post("/admin/companies", headers=admin, json=company_data).json()["id"]
    root = f"/companies/{tid}"
    assert tid in client.get("/me", headers=headers("negocio")).json()["companies"]
    resource = {
        "name": "Sandra",
        "days": list(range(7)),
        "opens": "09:00",
        "closes": "12:00",
    }
    rid = client.post(
        root + "/resources", headers=headers("negocio"), json=resource
    ).json()["id"]
    service = {"name": "Prueba", "duration": 30, "prep": 15, "rest": 15, "price": 100}
    sid = client.post(
        root + "/services", headers=headers("negocio"), json=service
    ).json()["id"]
    args = {"day": day(5), "resource_id": rid, "service_id": sid}

    def times():
        return client.get(root + "/slots", params=args).json()

    before = times()
    assert len(before) == 9
    payload = {
        "resource_id": rid,
        "service_id": sid,
        "client_name": "Ada",
        "start_at": before[0],
    }
    assert (
        client.post(root + "/appointments", json=payload, headers=headers()).status_code
        == 201
    )
    assert times() == before[4:]
    assert (
        client.post(
            root + "/closures",
            params={"day": args["day"], "resource_id": rid},
            headers=headers("negocio"),
        ).status_code
        == 200
    )
    assert not times()


def test_outbox_retry(monkeypatch):
    data = body(6)
    visit = client.post(company + "/appointments", headers=headers(), json=data).json()
    with db() as c:
        scope(c, 1)
        eid = str(
            c.execute(
                "select id from outbox where appointment_id=%s", (visit["id"],)
            ).fetchone()["id"]
        )
    actual = jobs.deliver

    def unavailable(tid, event_id):
        if event_id == eid:
            raise RuntimeError("cola temporalmente caída")
        return actual(tid, event_id)

    monkeypatch.setattr(jobs, "deliver", unavailable)
    with pytest.raises(RuntimeError):
        jobs.run()
    with db() as c:
        scope(c, 1)
        assert (
            c.execute("select published_at from outbox where id=%s", (eid,)).fetchone()[
                "published_at"
            ]
            is None
        )
    monkeypatch.setattr(jobs, "deliver", actual)
    jobs.run()
    batch = {
        "Records": [
            {"messageId": "ok", "body": json.dumps({"tid": 1, "id": eid})},
            {"messageId": "error", "body": "{"},
        ]
    }
    assert jobs.worker(batch, None) == {
        "batchItemFailures": [{"itemIdentifier": "error"}]
    }
    with db() as c:
        scope(c, 1)
        assert c.execute(
            "select attempts,outcome from deliveries where event_id=%s", (eid,)
        ).fetchall() == [{"attempts": 1, "outcome": "SENT"}]


def test_suspension_and_cancellation():
    path = company + "/appointments"
    payload = body(7)
    a = client.post(path, json=payload, headers=headers()).json()
    with db() as c:
        c.execute("update tenants set status='SUSPENDED' where id=1")
    assert client.post(path, json=payload, headers=headers()).status_code == 403
    assert client.get(path, headers=headers()).status_code == 200
    assert (
        client.patch(
            path + "/" + str(a["id"]),
            headers=headers(),
            json={"action": "CANCELLED", "version": 1},
        ).status_code
        == 200
    )
    with db() as c:
        c.execute("update tenants set status='ACTIVE' where id=1")


def test_staff_permissions_and_changes():
    staff = company + "/staff"
    permission = {"subject": "otro", "active": True}
    assert (
        client.post(staff, json=permission, headers=headers("negocio")).status_code
        == 200
    )
    assert (
        client.get(
            company + "/appointments?manage=true", headers=headers("otro")
        ).status_code
        == 200
    )
    assert client.get(company + "/settings", headers=headers("otro")).status_code == 403
    assert (
        client.post(staff, json=permission, headers=headers("otro")).status_code == 403
    )
    assert (
        client.post(
            staff, json={**permission, "active": False}, headers=headers("negocio")
        ).status_code
        == 200
    )
    assert (
        client.get(
            company + "/appointments?manage=true", headers=headers("otro")
        ).status_code
        == 403
    )
    c = client.get(company + "/catalog").json()
    r = c["resources"][1]
    assert (
        client.patch(
            company + "/resources/" + str(r["id"]),
            headers=headers("negocio"),
            json={**r, "opens": "10:00"},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            company + "/resources/" + str(r["id"]), headers=headers("negocio"), json=r
        ).status_code
        == 409
    )
    args = {"resource_id": r["id"], "day": day(8)}
    for route in ("/closures", "/reopen"):
        assert (
            client.post(
                company + route, headers=headers("negocio"), params=args
            ).status_code
            == 200
        )
    service = c["services"][1]
    path = company + "/services/" + str(service["id"])
    assert client.patch(path, headers=headers("norte"), json=service).status_code == 403
    payload = {**body(9), "service_id": service["id"]}
    prior = client.post(
        company + "/appointments", headers=headers(), json=payload
    ).json()
    assert (
        client.patch(
            path, headers=headers("negocio"), json={**service, "price": 19000}
        ).status_code
        == 200
    )
    assert (
        client.post(
            company + "/appointments",
            headers=headers(),
            json={**payload, "start_at": body(10)["start_at"]},
        ).status_code
        == 409
    )
    rows = client.get(company + "/appointments", headers=headers()).json()
    assert (
        next(a for a in rows if a["id"] == prior["id"])["quoted_price"]
        == service["price"]
    )


def test_push_receipts_and_consent(monkeypatch):
    from app import main

    monkeypatch.setattr(main, "DEMO", False)
    monkeypatch.setenv("EMAIL_ENABLED", "1")
    monkeypatch.setattr(
        main,
        "verified_contacts",
        lambda *_: {"email": "ok@example.org", "phone_number": None},
    )
    url = company + "/preferences"
    assert (
        client.post(
            url, headers=headers(), json={"email": "otro@example.org"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            url, headers=headers(), json={"email": "ok@example.org"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            company + "/push", headers=headers(), json={"token": "ExpoPushToken[demo]"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            url, headers=headers(), json={"email": "ok@example.org"}
        ).status_code
        == 200
    )
    assert client.get(url, headers=headers()).json()["push_enabled"]
    a = client.post(company + "/appointments", headers=headers(), json=body(11)).json()
    with db() as c:
        scope(c, 1)
        eid = str(
            c.execute(
                "select id from outbox where appointment_id=%s", (a["id"],)
            ).fetchone()["id"]
        )
    monkeypatch.setattr(jobs, "DEMO", False)

    def fake(channel, *_):
        if channel == "email":
            raise TimeoutError
        return "expo_ticket"

    monkeypatch.setattr(jobs, "send", fake)
    jobs.deliver(1, eid)
    jobs.deliver(1, eid)
    with db() as c:
        scope(c, 1)
        c.execute("update contacts set push_registered_at=now()-interval '1 day'")
        c.execute(
            "update deliveries set updated_at=now()-interval '20 minutes' where event_id=%s",
            (eid,),
        )
    monkeypatch.setattr(
        jobs,
        "receipts",
        lambda _: {
            "expo_ticket": {
                "status": "error",
                "details": {"error": "DeviceNotRegistered"},
            }
        },
    )
    jobs.reconcile(1)
    assert not client.get(url, headers=headers()).json()["push_enabled"]
    review = "/admin/1/deliveries"
    assert client.get(review, headers=headers("negocio")).status_code == 403
    item = client.get(review, headers=headers("super")).json()[0]
    assert item["event_id"] == eid and item["channel"] == "email"
    action = {"event_id": eid, "decision": "SENT", "channel": "email"}
    assert client.post(review, headers=headers("super"), json=action).status_code == 200
    assert client.post(review, headers=headers("super"), json=action).status_code == 409
    assert client.post("/me/unregister", headers=headers(), json={}).status_code == 200


def test_production_auth(monkeypatch):
    import time
    from types import SimpleNamespace

    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa

    from app import identity

    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(identity, "DEMO", False)
    monkeypatch.setenv("ISSUER", "https://issuer.example.org")
    monkeypatch.setenv("CLIENT_IDS", "web,mobile")
    monkeypatch.setattr(
        identity,
        "keys",
        lambda: SimpleNamespace(
            get_signing_key_from_jwt=lambda _: SimpleNamespace(key=rsa_key.public_key())
        ),
    )
    claims = {
        "sub": "user",
        "client_id": "web",
        "token_use": "access",
        "scope": "openid",
        "iss": "https://issuer.example.org",
        "exp": int(time.time()) + 300,
        "iat": int(time.time()),
    }

    def token(**values):
        return headers(jwt.encode({**claims, **values}, rsa_key, algorithm="RS256"))

    assert client.get("/admin", headers=headers("super")).status_code == 401
    assert client.get("/admin", headers=token()).status_code == 403
    assert (
        client.get(
            "/admin", headers=token(**{"cognito:groups": ["superadmin"]})
        ).status_code
        == 200
    )
    for change in [
        {"exp": 0},
        {"scope": "email"},
        {"client_id": "other"},
        {"iss": "invalid"},
        {"token_use": "id"},
    ]:
        assert client.get("/me", headers=token(**change)).status_code == 401


def test_parallel_traffic():
    import time

    path = company + "/appointments"
    payload = body(14)
    started = time.monotonic()

    def enter(i):
        return client.post(
            path, json=payload, headers=headers("otro" if i % 2 else "cliente")
        ).status_code

    with ThreadPoolExecutor(12) as pool:
        results = list(pool.map(enter, range(36)))
    assert results.count(201) == 1 and results.count(409) == 35
    print(f"36 solicitudes en {time.monotonic() - started:.2f} segundos")


def test_search_pages_filters_and_permissions():
    url = company + "/appointments/search"

    def query(user="negocio", **kwargs):
        return client.post(url, headers=headers(user), json=kwargs)

    assert query(manage=True, user="norte").status_code == 403
    assert query(size=51).status_code == 422
    assert query(day="0001-01-01").status_code == 422
    base = body(20)
    common = [
        set(
            client.get(
                company + "/slots",
                params={"day": day(20), "service_id": 1, "resource_id": rid},
            ).json()
        )
        for rid in (1, 2, 3)
    ]
    base["start_at"] = min(set.intersection(*common))
    new = []
    for i in (1, 2, 3):
        payload = {**base, "resource_id": i, "client_name": "Grupo ensayo " + str(i)}
        response = client.post(
            company + "/appointments",
            headers=headers("cliente" if i == 1 else "otro"),
            json=payload,
        )
        assert response.status_code == 201
        new.append(response.json()["id"])
    criteria = {
        "manage": True,
        "day": day(20),
        "size": 2,
        "text": "GRUPO",
        "state": "PENDING",
    }
    first = query(**criteria).json()
    second = query(cursor=first["next"], **criteria).json()
    assert [x["id"] for x in first["items"] + second["items"]] == new
    assert second["next"] is None
    assert len(query(resource_id=2, **criteria).json()["items"]) == 1
    assert not query(section="history", **criteria).json()["items"]
    mine = query(user="cliente", manage=False, day=day(20)).json()
    assert [x["id"] for x in mine["items"]] == new[:1]
    with db() as c:
        scope(c, 1)
        c.execute(
            "update appointments set hold_expires_at=now() where id=%s", (new[0],)
        )
    assert query(user="cliente", day=day(20)).json()["items"] == []
    gone = query(
        user="cliente", day=day(20), section="history", state="EXPIRED"
    ).json()["items"]
    assert [a["status"] for a in gone] == ["EXPIRED"]


def test_membership_context():
    assert 1 in client.get("/me", headers=headers("negocio")).json()["owned"]
    assert client.get("/me", headers=headers("norte")).json()["companies"] == [2]
    assert not client.get("/me", headers=headers("cliente")).json()["companies"]
    with db() as c:
        c.execute("select set_config('app.subject','norte',true)")
        assert [x["tenant_id"] for x in c.execute("select tenant_id from members")] == [
            2
        ]
        assert not c.execute("select * from appointments").fetchall()
        assert not c.execute("select * from payments").fetchall()
        scope(c, 1)
        assert not c.execute("select * from members where tenant_id=2").fetchall()
        c.commit()
        assert not c.execute("select * from members").fetchall()


def test_atomic_payment_correction_and_summary():
    auth = headers("super")
    data = {"name": "Cuentas", "admin": "negocio", "plan_id": 1}
    tid = client.post("/admin/companies", headers=auth, json=data).json()["id"]
    path = f"/admin/{tid}/payments"
    summary = f"/companies/{tid}/subscription"

    def owner():
        return client.get(summary, headers=headers("negocio")).json()

    def ledger():
        return client.get(f"/admin/{tid}/ledger", headers=auth).json()

    for sub in ("cliente", "norte", "super"):
        assert client.get(summary, headers=headers(sub)).status_code == 403
    assert (
        client.post(
            f"/companies/{tid}/staff",
            json={"subject": "otro", "active": True},
            headers=headers("negocio"),
        ).status_code
        == 200
    )
    assert client.get(summary, headers=headers("otro")).status_code == 403
    original = owner()
    deposit = {
        "bank": "Demo",
        "amount": 14990,
        "reference": "RECT-01",
        "paid_on": day(0),
    }
    first = client.post(path, headers=auth, json=deposit).json()
    assert owner()["paid_until"] > original["paid_until"]
    url = path + "/" + str(first["id"]) + "/correct"
    correction = {"amount": 5500, "reason": "Error de transcripción"}
    assert (
        client.post(url, headers=headers("negocio"), json=correction).status_code == 403
    )
    for invalid in (14990, 14990 * 25):
        assert (
            client.post(
                url, headers=auth, json={**correction, "amount": invalid}
            ).status_code
            == 422
        )
        assert not ledger()["payments"][0]["reason"]
    with ThreadPoolExecutor(3) as pool:
        responses = list(
            pool.map(
                lambda _: client.post(url, json=correction, headers=auth), range(3)
            )
        )
    assert all(r.status_code == 200 for r in responses)
    assert len({r.json()["id"] for r in responses}) == 1
    current = owner()
    assert current["paid_until"] == original["paid_until"]
    assert (
        current["balance"]["partial"] == 5500
        and current["balance"]["next_amount"] == 9490
    )
    assert len(current["payments"]) == 2 and current["payments"][1]["reversed"]
    assert current["payments"][0]["corrects"] == first["id"]
    assert not {"actor", "bank", "reason", "reference"}.intersection(
        current["payments"][0]
    )
    assert client.post(path, headers=auth, json=deposit).status_code == 409
    assert [e["action"] for e in ledger()["audit"]][:2] == ["CORRECTION", "REVERSAL"]
