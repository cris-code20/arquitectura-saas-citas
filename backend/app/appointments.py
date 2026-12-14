import hashlib
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, Field

from .db import audit, db, tenant
from .identity import identity, member

router = APIRouter(prefix="/companies/{tid}")
fields = "id,service_name,quoted_price,client_name,resource_id,service_id,start_at,end_at,status,hold_expires_at,version"


def event(c, tid, a):
    c.execute(
        "insert into outbox(tenant_id,appointment_id,version,kind) values(%s,%s,%s,%s)",
        (tid, a["id"], a["version"], a["status"]),
    )
    if a["status"] == "CONFIRMED" and a["start_at"] > datetime.now(UTC) + timedelta(
        hours=24
    ):
        c.execute(
            """insert into outbox(tenant_id,appointment_id,version,kind,available_at)
        values(%s,%s,%s,'REMINDER',greatest(now(),%s-interval '24 hours'))""",
            (tid, a["id"], a["version"], a["start_at"]),
        )


def expire(c, tid):
    for a in c.execute("""update appointments set status='EXPIRED',version=version+1
      where status='PENDING' and hold_expires_at<=clock_timestamp() returning id,status,version"""):
        event(c, tid, a)


def slots(c, t, resource_id, service_id, day, skip=None):
    zone = ZoneInfo(t["zone"])
    s = c.execute(
        "select * from services where id=%s and published", (service_id,)
    ).fetchone()
    r = c.execute(
        "select * from resources where id=%s and published", (resource_id,)
    ).fetchone()
    if not s or not r or not t["published"]:
        raise HTTPException(404, "Servicio o profesional no disponible")
    if (
        not t["today"] <= day <= t["today"] + timedelta(days=120)
        or day.weekday() not in r["days"]
    ):
        return {}
    if c.execute(
        "select 1 from closures where resource_id=%s and day=%s", (resource_id, day)
    ).fetchone():
        return {}
    start = datetime.combine(day, r["opens"], zone).astimezone(UTC)
    close = datetime.combine(day, r["closes"], zone).astimezone(UTC)
    busy = c.execute(
        """select occupied from appointments where resource_id=%s and id is distinct from %s
        and (status='CONFIRMED' or (status='PENDING' and hold_expires_at>now()))
        and occupied && tstzrange(%s,%s)""",
        (resource_id, skip, start, close),
    ).fetchall()
    result = {}
    now = datetime.now(UTC)
    while start < close:
        actual = start + timedelta(minutes=s["prep"])
        end = actual + timedelta(minutes=s["duration"])
        until = end + timedelta(minutes=s["rest"])
        if (
            start > now
            and until <= close
            and all(
                b["occupied"].upper <= start or until <= b["occupied"].lower
                for b in busy
            )
        ):
            result[actual] = (end, start, until)
        start += timedelta(minutes=15)
    return result


@router.get("/slots")
def available(tid: int, resource_id: int, service_id: int, day: date):
    with db() as c:
        t = tenant(c, tid, True)
        return list(slots(c, t, resource_id, service_id, day))


def validate(c, t, r, s, at, skip=None):
    day = at.astimezone(ZoneInfo(t["zone"])).date()
    interval = slots(c, t, r, s, day, skip).get(at.astimezone(UTC))
    if not interval:
        raise HTTPException(409, "El horario ya no está disponible")
    return interval


def once(c, tid, user, op, key, data, fn):
    digest = hashlib.sha256(data.model_dump_json().encode()).hexdigest()
    params = (tid, user["sub"], op, key)
    if not c.execute(
        "insert into requests values(%s,%s,%s,%s,%s,null) on conflict do nothing returning key",
        (*params, digest),
    ).fetchone():
        row = c.execute(
            "select result,digest from requests where tenant_id=%s and subject=%s and operation=%s and key=%s",
            params,
        ).fetchone()
        if row["digest"] != digest:
            raise HTTPException(409, "La clave ya se usó con otros datos")
        return row["result"]
    result = fn()
    c.execute(
        "update requests set result=%s where tenant_id=%s and subject=%s and operation=%s and key=%s",
        (Jsonb(jsonable_encoder(result)), *params),
    )
    return result


class Booking(BaseModel):
    service_id: int
    revision: int = Field(default=1, ge=1)
    resource_id: int
    start_at: AwareDatetime
    client_name: str = Field(min_length=2, max_length=100, pattern=r"\S")


class Change(BaseModel):
    action: Literal[
        "CONFIRMED", "CANCELLED", "REJECTED", "COMPLETED", "NO_SHOW", "RESCHEDULE"
    ]
    start_at: AwareDatetime | None = None
    version: int


@router.post("/appointments", status_code=201)
def reserve(
    tid: int,
    data: Booking,
    user=Depends(identity),
    idempotency_key: str = Header(min_length=1, max_length=100),
):
    with db() as c:
        t = tenant(c, tid, True)

        def create():
            expire(c, tid)
            end, lower, upper = validate(
                c, t, data.resource_id, data.service_id, data.start_at
            )
            service = c.execute(
                "select name,price from services where id=%s and revision=%s",
                (data.service_id, data.revision),
            ).fetchone()
            if not service:
                raise HTTPException(
                    409, "Los datos del servicio cambiaron. Actualiza el catálogo."
                )
            a = c.execute(
                f"""insert into appointments(tenant_id,customer,service_name,quoted_price,client_name,service_id,resource_id,start_at,end_at,occupied,hold_expires_at)
              values(%s,%s,%s,%s,%s,%s,%s,%s,%s,tstzrange(%s,%s),least(%s,clock_timestamp()+%s*interval '1 minute')) returning {fields}""",
                (
                    tid,
                    user["sub"],
                    service["name"],
                    service["price"],
                    data.client_name.strip(),
                    data.service_id,
                    data.resource_id,
                    data.start_at,
                    end,
                    lower,
                    upper,
                    data.start_at,
                    t["hold_minutes"],
                ),
            ).fetchone()
            event(c, tid, a)
            return a

        return once(c, tid, user, "book", idempotency_key, data, create)


class PageCursor(BaseModel):
    at: AwareDatetime
    id: int = Field(gt=0, le=2147483647)


class AgendaSearch(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}
    manage: bool = False
    section: Literal["active", "history"] = "active"
    day: date | None = None
    resource_id: int | None = Field(None, gt=0, le=2147483647)
    state: (
        Literal[
            "CONFIRMED",
            "PENDING",
            "COMPLETED",
            "NO_SHOW",
            "REJECTED",
            "CANCELLED",
            "EXPIRED",
        ]
        | None
    ) = None
    text: str = Field(default="", max_length=80)
    cursor: PageCursor | None = None
    size: int = Field(default=20, ge=1, le=50)


@router.post("/appointments/search")
def search(tid: int, data: AgendaSearch, user=Depends(identity)):
    with db() as c:
        t = tenant(c, tid)
        filters = []
        args = []
        if data.manage:
            member(c, user)
        else:
            filters.append("customer=%s")
            args.append(user["sub"])
        active = data.section == "active"
        # NOW() es estable dentro de la transacción. La tarea periódica persiste las expiraciones.
        active_clause = (
            "(status='CONFIRMED' or (status='PENDING' and hold_expires_at>now()))"
        )
        filters.append(active_clause if active else "NOT " + active_clause)
        if data.day:
            if data.day.year not in range(1900, 9999):
                raise HTTPException(422, "Fecha fuera de rango")
            filters.append(
                "start_at >= (%s::date::timestamp at time zone %s) and start_at < ((%s::date+1)::timestamp at time zone %s)"
            )
            args.extend([data.day, t["zone"], data.day, t["zone"]])
        if data.resource_id:
            filters.append("resource_id=%s")
            args.append(data.resource_id)
        if data.state:
            if data.state == "EXPIRED":
                filters.append(
                    "(status='EXPIRED' or (status='PENDING' and hold_expires_at<=now()))"
                )
            elif data.state == "PENDING":
                filters.append("status='PENDING' and hold_expires_at>now()")
            else:
                filters.append("status=%s")
                args.append(data.state)
        if data.text:
            filters.append(
                "(strpos(lower(client_name),lower(%s))>0 or strpos(lower(service_name),lower(%s))>0)"
            )
            args.extend([data.text, data.text])
        if data.cursor:
            filters.append("(start_at,id) " + (">" if active else "<") + " (%s,%s)")
            args.extend([data.cursor.at, data.cursor.id])
        order = "ASC" if active else "DESC"
        args.append(data.size + 1)
        rows = c.execute(
            f"""select {fields},(status='PENDING' and hold_expires_at<=now()) as elapsed
            from appointments where {" and ".join(filters)}
            order by start_at {order},id {order} limit %s""",
            args,
        ).fetchall()
        more = len(rows) > data.size
        items = rows[: data.size]
        for item in items:
            if item.pop("elapsed"):
                item["status"] = "EXPIRED"
        return {
            "items": items,
            "next": {"at": items[-1]["start_at"], "id": items[-1]["id"]}
            if more
            else None,
        }


@router.get("/appointments")
def listing(tid: int, manage: bool = False, user=Depends(identity)):
    # Compatibilidad con los clientes anteriores al listado paginado.
    with db() as c:
        tenant(c, tid)
        if manage:
            member(c, user)
        expire(c, tid)
        return c.execute(
            f"""select {fields} from appointments where (%s or customer=%s)
            order by (status in ('PENDING','CONFIRMED')) desc,
            case when status in ('PENDING','CONFIRMED') then start_at end asc,start_at desc,id desc limit 100""",
            (manage, user["sub"]),
        ).fetchall()


@router.patch("/appointments/{aid}")
def change(
    tid: int,
    aid: int,
    data: Change,
    user=Depends(identity),
    idempotency_key: str = Header(min_length=1, max_length=100),
):
    with db() as c:
        t = tenant(c, tid, data.action != "CANCELLED")

        def update():
            admin = member(c, user, False)
            a = c.execute(
                "select * from appointments where id=%s and (%s or customer=%s) for update",
                (aid, admin, user["sub"]),
            ).fetchone()
            if not a:
                raise HTTPException(404, "Cita inexistente")
            action = data.action
            now = datetime.now(UTC)
            if not admin and (action != "CANCELLED" or a["start_at"] <= now):
                raise HTTPException(403, "Acción no permitida")
            allowed = {
                "PENDING": ["CONFIRMED", "CANCELLED", "REJECTED", "RESCHEDULE"],
                "CONFIRMED": ["CANCELLED", "COMPLETED", "NO_SHOW", "RESCHEDULE"],
            }
            if (
                action not in allowed.get(a["status"], [])
                or data.version != a["version"]
            ):
                raise HTTPException(409, "El estado de la cita cambió")
            if action in ("COMPLETED", "NO_SHOW") and a["start_at"] > now:
                raise HTTPException(409, "La cita todavía no comienza")
            at, end, lo, hi = (
                a["start_at"],
                a["end_at"],
                a["occupied"].lower,
                a["occupied"].upper,
            )
            if action == "RESCHEDULE":
                if not data.start_at:
                    raise HTTPException(422, "Falta fecha")
                expire(c, tid)
                at = data.start_at
                end, lo, hi = validate(c, t, a["resource_id"], a["service_id"], at, aid)
                action = a["status"]
            updated = c.execute(
                f"""update appointments set status=%s,version=version+1,start_at=%s,end_at=%s,
                occupied=tstzrange(%s,%s),hold_expires_at=least(hold_expires_at,%s)
                where id=%s and version=%s and (status!='PENDING' or hold_expires_at>clock_timestamp())
                returning {fields}""",
                (action, at, end, lo, hi, at, aid, data.version),
            ).fetchone()
            if not updated:
                raise HTTPException(409, "La reserva provisional venció")
            event(c, tid, updated)
            audit(c, tid, user["sub"], data.action, appointment=aid)
            return updated

        return once(c, tid, user, "change/" + str(aid), idempotency_key, data, update)
