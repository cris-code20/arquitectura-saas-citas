import os
from datetime import date, time
from typing import Annotated, Literal
from uuid import UUID, uuid4

import boto3
import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints

from . import appointments, billing
from .db import DEMO, audit, db, scope, tenant
from .identity import identity, member

app = FastAPI(
    title="Turno", version="0.2.0", openapi_url="/openapi.json" if DEMO else None
)


@app.middleware("http")
async def requests(request: Request, call_next):
    import json
    import time

    rid = str(uuid4())
    start = time.monotonic()
    try:
        response = await call_next(request)
    except psycopg.OperationalError:
        response = JSONResponse(
            status_code=503, content={"detail": "Servicio temporalmente no disponible"}
        )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Request-ID"] = rid
    response.headers["X-Content-Type-Options"] = "nosniff"
    if not DEMO:
        print(
            json.dumps(
                {
                    "request_id": rid,
                    "tenant_id": request.path_params.get("tid"),
                    "route": getattr(request.scope.get("route"), "path", "unknown"),
                    "code": response.status_code,
                    "ms": round(1000 * (time.monotonic() - start)),
                }
            )
        )
    return response


@app.get("/ready")
def ready(user=Depends(identity)):
    with db() as c:
        row = c.execute(
            "select not (rolsuper or rolbypassrls) as limited, to_regclass('public.allocations') is not null as migrated from pg_roles where rolname=current_user"
        ).fetchone()
        if not all(row.values()):
            raise HTTPException(503, "Base de datos no preparada")
    return {"ready": True}


app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv(
        "WEB_ORIGIN", "http://127.0.0.1:3000,http://localhost:3000"
    ).split(","),
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
)
app.include_router(appointments.router)
app.include_router(billing.router)
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=2, max_length=90)
]


@app.exception_handler(psycopg.IntegrityError)
async def conflict(request, exc):
    return JSONResponse(
        status_code=409, content={"detail": "Horario ocupado o registro duplicado"}
    )


@app.get("/health")
def health():
    return {"ok": True, "demo": DEMO}


@app.get("/companies")
def companies():
    with db() as c:
        return c.execute(
            "select id,name,zone,hold_minutes,(now() at time zone zone)::date as today from tenants where published order by id"
        ).fetchall()


@app.get("/me")
def me(user=Depends(identity)):
    with db() as c:
        c.execute("select set_config('app.subject', %s,true)", (user["sub"],))
        rows = c.execute(
            "select tenant_id,role from members where subject=%s and active order by tenant_id",
            (user["sub"],),
        ).fetchall()
        return {
            **user,
            "companies": [r["tenant_id"] for r in rows],
            "owned": [r["tenant_id"] for r in rows if r["role"] == "OWNER"],
        }


@app.get("/companies/{tid}/catalog")
def catalog(tid: int):
    with db() as c:
        t = tenant(c, tid)
        if not t["published"]:
            raise HTTPException(404)
        return {
            "services": c.execute(
                "select id,revision,name,price,duration,prep,rest from services where published order by id"
            ).fetchall(),
            "resources": c.execute(
                "select id,revision,name,days,opens,closes from resources where published order by id"
            ).fetchall(),
        }


class Service(BaseModel):
    name: Name
    price: int = Field(ge=0, le=1000000000)
    duration: int = Field(ge=5, le=720)
    prep: int = Field(default=0, ge=0, le=120)
    rest: int = Field(default=0, ge=0, le=120)


class Resource(BaseModel):
    name: Name
    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7)
    opens: time
    closes: time


@app.post("/companies/{tid}/services")
def add_service(tid: int, data: Service, user=Depends(identity)):
    with db() as c:
        tenant(c, tid, True)
        member(c, user, owner=True)
        row = c.execute(
            "insert into services(tenant_id,name,price,duration,prep,rest) values (%s,%s,%s,%s,%s,%s) returning id",
            (tid, data.name, data.price, data.duration, data.prep, data.rest),
        ).fetchone()
        audit(c, tid, user["sub"], "SERVICE", **row)
        return row


@app.post("/companies/{tid}/resources")
def add_resource(tid: int, data: Resource, user=Depends(identity)):
    with db() as c:
        t = tenant(c, tid, True, True)
        member(c, user, owner=True)
        if data.closes <= data.opens:
            raise HTTPException(422, "Revisa el horario")
        if c.execute(
            "select count(*)>= (select max_resources from plans where id=%s) as full from resources where published",
            (t["plan_id"],),
        ).fetchone()["full"]:
            raise HTTPException(409, "Alcanzaste el límite de profesionales del plan")
        row = c.execute(
            "insert into resources(tenant_id,name,days,opens,closes) values(%s,%s,%s,%s,%s) returning id",
            (tid, data.name, data.days, data.opens, data.closes),
        ).fetchone()
        audit(c, tid, user["sub"], "RESOURCE", **row)
        return row


@app.post("/companies/{tid}/closures")
def closure(tid: int, resource_id: int, day: date, user=Depends(identity)):
    with db() as c:
        tenant(c, tid, True, True)
        member(c, user, owner=True)
        c.execute("insert into closures values(%s,%s,%s)", (tid, resource_id, day))
        audit(c, tid, user["sub"], "CLOSURE", resource=resource_id, day=day.isoformat())
        return {"ok": True}


class Preferences(BaseModel):
    email: str | None = Field(
        None, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254
    )
    phone: str | None = Field(None, pattern=r"^\+[1-9]\d{7,14}$")
    model_config = {"extra": "forbid"}


def verified_contacts(user, authorization):
    if DEMO:
        return {}
    import httpx

    try:
        resp = httpx.get(
            os.environ["AUTH_DOMAIN"] + "/oauth2/userInfo",
            headers={"Authorization": authorization},
            timeout=5,
        )
        resp.raise_for_status()
        claims = resp.json()
    except (KeyError, httpx.HTTPError, ValueError) as exc:
        raise HTTPException(503, "No se pudo verificar tu cuenta") from exc
    if claims.get("sub") != user["sub"]:
        raise HTTPException(403, "Cuenta incorrecta")
    return {
        key: claims.get(key)
        if str(claims.get(key + "_verified")).lower() == "true"
        else None
        for key in ("email", "phone_number")
    }


@app.get("/companies/{tid}/preferences")
def get_preferences(tid: int, user=Depends(identity)):
    with db() as c:
        tenant(c, tid)
        return c.execute(
            "select email,phone,push_enabled,verified from contacts where subject=%s",
            (user["sub"],),
        ).fetchone() or {
            "email": None,
            "phone": None,
            "push_enabled": False,
            "verified": False,
        }


@app.post("/companies/{tid}/preferences")
def preferences(
    tid: int,
    data: Preferences,
    user=Depends(identity),
    authorization: str = Header(default=""),
):
    if not DEMO and (data.email or data.phone):
        verified = verified_contacts(user, authorization)
        if (data.email and data.email != verified["email"]) or (
            data.phone and data.phone != verified["phone_number"]
        ):
            raise HTTPException(
                422,
                "Usa exclusivamente el correo y el teléfono verificados en tu cuenta",
            )
        if (
            data.email
            and not os.getenv("EMAIL_ENABLED")
            or data.phone
            and not os.getenv("WA_ENABLED")
        ):
            raise HTTPException(503, "Canal de avisos no habilitado")
    with db() as c:
        tenant(c, tid)
        c.execute(
            """insert into contacts(tenant_id,subject,email,phone,verified) values(%s,%s,%s,%s,%s)
        on conflict(tenant_id,subject) do update set email=excluded.email,phone=excluded.phone,verified=excluded.verified""",
            (tid, user["sub"], data.email, data.phone, not DEMO),
        )
        audit(
            c,
            tid,
            user["sub"],
            "CONTACT_CONSENT",
            email=bool(data.email),
            phone=bool(data.phone),
        )
        return {"ok": True}


class Push(BaseModel):
    token: str | None = Field(
        ..., max_length=240, pattern=r"^(Expo|Exponent)PushToken\[[\w-]+\]$"
    )


@app.post("/companies/{tid}/push")
def push(tid: int, data: Push, user=Depends(identity)):
    with db() as c:
        tenant(c, tid, lock=True)
        if data.token:
            c.execute(
                "update contacts set push=null,push_enabled=false where push=%s",
                (data.token,),
            )
        c.execute(
            """insert into contacts(tenant_id,subject,push,push_enabled) values(%s,%s,%s,%s)
         on conflict(tenant_id,subject) do update set push=excluded.push,push_enabled=excluded.push_enabled,push_registered_at=now()""",
            (tid, user["sub"], data.token, bool(data.token)),
        )
        audit(c, tid, user["sub"], "PUSH_CONSENT", enabled=bool(data.token))
        return {"ok": True}


@app.post("/me/unregister")
def unregister(user=Depends(identity)):
    with db() as c:
        for row in c.execute("select id from tenants order by id").fetchall():
            scope(c, row["id"])
            c.execute(
                "update contacts set push_enabled=false,push=null where subject=%s",
                (user["sub"],),
            )
    return {"ok": True}


@app.post("/companies/{tid}/files")
def upload(
    tid: int,
    kind: Literal["image/png", "image/jpeg", "application/pdf"],
    user=Depends(identity),
):
    with db() as c:
        tenant(c, tid, True)
        member(c, user, owner=True)
        if not os.getenv("BUCKET"):
            raise HTTPException(503, "Falta configurar S3")
        fid = c.execute(
            "insert into private_files(tenant_id,kind,owner_subject) values(%s,%s,%s) returning id",
            (tid, kind, user["sub"]),
        ).fetchone()["id"]
        key = f"{tid}/{fid}"
        audit(c, tid, user["sub"], "UPLOAD", key=key)
        return {
            "id": fid,
            **boto3.client("s3").generate_presigned_post(
                os.environ["BUCKET"],
                key,
                Fields={"Content-Type": kind},
                Conditions=[
                    {"Content-Type": kind},
                    ["content-length-range", 1, 5000000],
                ],
                ExpiresIn=300,
            ),
        }


@app.get("/companies/{tid}/files/{fid}")
def download(tid: int, fid: UUID, user=Depends(identity)):
    with db() as c:
        tenant(c, tid)
        member(c, user, owner=True)
        if not c.execute("select id from private_files where id=%s", (fid,)).fetchone():
            raise HTTPException(404, "Archivo inexistente")
        if not os.getenv("BUCKET"):
            raise HTTPException(503, "Falta configurar S3")
        key = f"{tid}/{fid}"
        audit(c, tid, user["sub"], "DOWNLOAD", key=key)
        return {
            "url": boto3.client("s3").generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": os.environ["BUCKET"],
                    "Key": key,
                    "ResponseContentDisposition": "attachment",
                    "ResponseContentType": "application/octet-stream",
                },
                ExpiresIn=120,
            )
        }


class EditService(Service):
    revision: int


class EditResource(Resource):
    revision: int


@app.patch("/companies/{tid}/services/{sid}")
def edit_service(tid: int, sid: int, data: EditService, user=Depends(identity)):
    with db() as c:
        tenant(c, tid, True, True)
        member(c, user, owner=True)
        current = c.execute(
            "select * from services where id=%s and revision=%s", (sid, data.revision)
        ).fetchone()
        if not current:
            raise HTTPException(409, "Actualiza el catálogo antes de editar")
        if (
            any(current[k] != getattr(data, k) for k in ("duration", "prep", "rest"))
            and c.execute(
                "select 1 from appointments where service_id=%s and status in ('CONFIRMED','PENDING') and end_at>now()",
                (sid,),
            ).fetchone()
        ):
            raise HTTPException(
                409, "Hay citas activas. Crea otro servicio para cambiar los tiempos."
            )
        c.execute(
            """update services set name=%s,price=%s,duration=%s,prep=%s,rest=%s,revision=revision+1 where id=%s""",
            (data.name, data.price, data.duration, data.prep, data.rest, sid),
        )
        audit(
            c, tid, user["sub"], "EDIT_SERVICE", service=sid, revision=data.revision + 1
        )
        return {"ok": True}


@app.patch("/companies/{tid}/resources/{rid}")
def edit_resource(tid: int, rid: int, data: EditResource, user=Depends(identity)):
    with db() as c:
        tenant(c, tid, True, True)
        member(c, user, owner=True)
        if data.closes <= data.opens:
            raise HTTPException(422, "Revisa el horario")
        if not c.execute(
            """update resources set name=%s,opens=%s,closes=%s,days=%s,revision=revision+1
         where id=%s and revision=%s returning id""",
            (data.name, data.opens, data.closes, data.days, rid, data.revision),
        ).fetchone():
            raise HTTPException(409, "Actualiza el horario antes de editar")
        audit(
            c,
            tid,
            user["sub"],
            "EDIT_RESOURCE",
            resource=rid,
            revision=data.revision + 1,
        )
        return {"ok": True}


class Access(BaseModel):
    subject: Name
    active: bool


@app.get("/companies/{tid}/settings")
def settings(tid: int, user=Depends(identity)):
    with db() as c:
        tenant(c, tid)
        member(c, user, owner=True)
        return {
            "staff": c.execute(
                "select subject from members where role='SCHEDULER' and active order by subject"
            ).fetchall(),
            "closures": c.execute(
                "select resource_id,day from closures where day>=current_date-1 order by day"
            ).fetchall(),
        }


@app.post("/companies/{tid}/staff")
def staff(tid: int, data: Access, user=Depends(identity)):
    with db() as c:
        tenant(c, tid, data.active, True)
        member(c, user, owner=True)
        if not c.execute(
            """insert into members(tenant_id,subject,active,role) values(%s,%s,%s,'SCHEDULER')
            on conflict(tenant_id,subject) do update set active=excluded.active where members.role='SCHEDULER' returning subject""",
            (tid, data.subject, data.active),
        ).fetchone():
            raise HTTPException(409, "No puedes modificar al propietario")
        audit(c, tid, user["sub"], "STAFF", subject=data.subject, active=data.active)
        return {"ok": True}


@app.post("/companies/{tid}/reopen")
def reopen(tid: int, resource_id: int, day: date, user=Depends(identity)):
    with db() as c:
        tenant(c, tid, True, True)
        member(c, user, owner=True)
        if not c.execute(
            "delete from closures where resource_id=%s and day=%s returning day",
            (resource_id, day),
        ).fetchone():
            raise HTTPException(404)
        audit(c, tid, user["sub"], "REOPEN", resource=resource_id, day=str(day))
        return {"ok": True}
