import hashlib
from datetime import date, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil.relativedelta import relativedelta
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .db import audit, db, scope, tenant
from .identity import identity, member, operator

router = APIRouter()


class Company(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    admin: str = Field(min_length=2, max_length=128)
    plan_id: int
    zone: str = "America/Santiago"
    cadence: Literal["monthly", "annual"] = "monthly"
    hold_minutes: int = Field(default=15, ge=1, le=1440)
    grace_days: int = Field(default=5, ge=0, le=30)


@router.post("/admin/companies")
def create(data: Company, user=Depends(identity)):
    operator(user)
    try:
        ZoneInfo(data.zone)
    except (ValueError, ZoneInfoNotFoundError):
        raise HTTPException(422, "Zona horaria inválida") from None
    with db() as c:
        due = c.execute(
            "select (now() at time zone %s)::date+30 as due", (data.zone,)
        ).fetchone()["due"]
        row = c.execute(
            """insert into tenants(name,zone,plan_id,paid_until,anchor_day,cadence,hold_minutes,grace_days)
            values (%s,%s,%s,%s,%s,%s,%s,%s) returning id""",
            (
                data.name,
                data.zone,
                data.plan_id,
                due,
                due.day,
                data.cadence,
                data.hold_minutes,
                data.grace_days,
            ),
        ).fetchone()
        scope(c, row["id"])
        c.execute(
            "insert into members(tenant_id,subject) values(%s,%s)",
            (row["id"], data.admin),
        )
        audit(c, row["id"], user["sub"], "CREATE", admin=data.admin)
        return row


@router.get("/admin")
def overview(user=Depends(identity)):
    operator(user)
    with db() as c:
        return {
            "plans": c.execute("select * from plans order by id").fetchall(),
            "companies": c.execute(
                "select *, (now() at time zone zone)::date as today from tenants order by id"
            ).fetchall(),
        }


class Plan(BaseModel):
    name: str = Field(min_length=2, max_length=60, pattern=r"\S")
    monthly: int = Field(gt=0, le=100000000)
    annual: int = Field(gt=0, le=1200000000)
    max_resources: int = Field(ge=1, le=1000)


@router.post("/admin/plans")
def add_plan(data: Plan, user=Depends(identity)):
    operator(user)
    with db() as c:
        plan = c.execute(
            "insert into plans(name,monthly,annual,currency,max_resources) values(%s,%s,%s,'CLP',%s) returning *",
            (data.name.strip(), data.monthly, data.annual, data.max_resources),
        ).fetchone()
        c.execute(
            "insert into plan_history(actor,plan_id) values(%s,%s)",
            (user["sub"], plan["id"]),
        )
        return plan


class Transfer(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}
    reference: str = Field(min_length=3, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    bank: str = Field(min_length=2, max_length=60, pattern=r"^[\p{L}0-9 .-]+$")
    paid_on: date
    amount: int = Field(strict=True, gt=0, le=28800000000)


class Reversal(BaseModel):
    reason: str = Field(min_length=8, max_length=250, pattern=r"\S")


def terms(c, t):
    plan = c.execute("select * from plans where id=%s", (t["plan_id"],)).fetchone()
    price = plan[t["cadence"]]
    if price <= 0 or plan["currency"] != "CLP":
        raise HTTPException(422, "El plan debe tener un importe positivo en CLP")
    return price, relativedelta(
        months=1 if t["cadence"] == "monthly" else 12, day=t["anchor_day"]
    )


def credited(c, start):
    return c.execute(
        """select coalesce(sum(a.amount),0)::bigint as paid from allocations a
     left join reversals r using(tenant_id,payment_id) where r.payment_id is null and starts=%s""",
        (start,),
    ).fetchone()["paid"]


def balance(c, t):
    unit, step = terms(c, t)
    start = t["paid_until"]
    partial = credited(c, start)
    due = 0
    while start <= t["today"]:
        due += unit
        start += step
    return {
        "due": max(0, due - partial),
        "partial": partial,
        "next_amount": unit - partial,
        "currency": "CLP",
    }


def status(t, until, future="ACTIVE"):
    if until > t["today"]:
        return future
    return (
        "PAST_DUE"
        if until + timedelta(days=t["grace_days"]) > t["today"]
        else "SUSPENDED"
    )


@router.post("/admin/{tid}/payments")
def pay(tid: int, data: Transfer, user=Depends(identity)):
    operator(user)
    with db() as c:
        t = tenant(c, tid, lock=True)
        bank = " ".join(data.bank.upper().split())
        ref = data.reference.upper()
        op = hashlib.sha256(f"{bank}|{data.paid_on}|{ref}".encode()).hexdigest()
        previous = c.execute(
            "select p.*,r.payment_id as reversed_id from payments p left join reversals r on (p.tenant_id,p.id)=(r.tenant_id,r.payment_id) where operation=%s",
            (op,),
        ).fetchone()
        if previous:
            if previous["amount"] != data.amount or previous["reversed_id"]:
                raise HTTPException(
                    409,
                    "La transferencia ya fue registrada con otro importe o fue anulada",
                )
            previous.pop("reversed_id")
            return previous
        if t["status"] == "CANCELLED" or data.paid_on > t["today"]:
            raise HTTPException(422, "Fecha futura o suscripción cancelada")
        return allocate(
            c,
            t,
            user,
            data.amount,
            bank,
            data.paid_on,
            f"{data.paid_on}/{bank}/{ref}",
            op,
        )


def allocate(c, t, user, amount, bank, paid_on, reference, op, corrects=None):
    tid = t["id"]
    price, step = terms(c, t)
    start = t["paid_until"]
    previous_paid = credited(c, start)
    remaining = amount
    if remaining + previous_paid > price * 24:
        raise HTTPException(422, "Máximo 24 períodos por transferencia")
    row = c.execute(
        """insert into payments(tenant_id,reference,bank,paid_on,actor,amount,currency,operation,previous_until,previous_status,corrects)
      values(%s,%s,%s,%s,%s,%s,'CLP',%s,%s,%s,%s) on conflict do nothing returning *""",
        (
            tid,
            reference,
            bank,
            paid_on,
            user["sub"],
            remaining,
            op,
            start,
            t["status"],
            corrects,
        ),
    ).fetchone()
    if not row:
        raise HTTPException(409, "La operación bancaria ya existe")
    while remaining:
        end = start + step
        portion = min(remaining, price - previous_paid)
        c.execute(
            "insert into allocations values(%s,%s,%s,%s,%s,%s,%s)",
            (tid, row["id"], start, end, t["plan_id"], price, portion),
        )
        remaining -= portion
        if previous_paid + portion == price:
            start = end
        previous_paid = 0
    future = (
        "TRIAL" if start == t["paid_until"] and t["status"] == "TRIAL" else "ACTIVE"
    )
    c.execute(
        "update tenants set paid_until=%s,status=%s where id=%s",
        (start, status(t, start, future), tid),
    )
    audit(
        c,
        tid,
        user["sub"],
        "CORRECTION" if corrects else "PAYMENT",
        corrects=corrects,
        payment=row["id"],
        amount=amount,
        previous_until=str(t["paid_until"]),
        paid_until=str(start),
    )
    return row


@router.post("/admin/{tid}/payments/{pid}/reverse")
def reverse(tid: int, pid: int, data: Reversal, user=Depends(identity)):
    operator(user)
    if len(data.reason.strip()) < 8:
        raise HTTPException(422, "Explica el motivo de la anulación")
    with db() as c:
        t = tenant(c, tid, lock=True)
        undo(c, t, user, pid, data.reason)
        return {"paid_until": t["paid_until"], "status": t["status"]}


def undo(c, t, user, pid, reason):
    tid = t["id"]
    previous = c.execute("""select p.* from payments p left join reversals r on (p.tenant_id,p.id)=(r.tenant_id,r.payment_id)
     where r.payment_id is null order by p.id desc limit 1""").fetchone()
    if (
        not previous
        or previous["id"] != pid
        or not previous["previous_until"]
        or t["status"] == "CANCELLED"
    ):
        raise HTTPException(409, "Solo se puede anular la última transferencia vigente")
    c.execute(
        "insert into reversals(tenant_id,payment_id,actor,reason) values(%s,%s,%s,%s)",
        (tid, pid, user["sub"], reason.strip()),
    )
    until = previous["previous_until"]
    new_status = status(
        t, until, "TRIAL" if previous["previous_status"] == "TRIAL" else "ACTIVE"
    )
    c.execute(
        "update tenants set paid_until=%s,status=%s where id=%s",
        (until, new_status, tid),
    )
    audit(
        c,
        tid,
        user["sub"],
        "REVERSAL",
        payment=pid,
        amount=previous["amount"],
        paid_until=str(until),
    )
    t.update(paid_until=until, status=new_status)
    return previous


class Correction(Reversal):
    amount: int = Field(strict=True, gt=0, le=28800000000)


@router.post("/admin/{tid}/payments/{pid}/correct")
def correct(tid: int, pid: int, data: Correction, user=Depends(identity)):
    operator(user)
    if len(data.reason.strip()) < 8:
        raise HTTPException(422, "Explica el motivo de la rectificación")
    with db() as c:
        t = tenant(c, tid, lock=True)
        existing = c.execute(
            "select * from payments where corrects=%s", (pid,)
        ).fetchone()
        if existing:
            prior = c.execute(
                "select reason,actor from reversals where payment_id=%s", (pid,)
            ).fetchone()
            if (
                existing["amount"] == data.amount
                and prior["reason"] == data.reason.strip()
                and prior["actor"] == user["sub"]
            ):
                return existing
            raise HTTPException(409, "Esta operación ya fue rectificada")
        previous = undo(c, t, user, pid, data.reason)
        if previous["amount"] == data.amount:
            raise HTTPException(422, "El monto debe ser distinto al original")
        reference = "/".join(previous["reference"].split("/")[:3]) + f"/R{pid}"
        return allocate(
            c,
            t,
            user,
            data.amount,
            previous["bank"],
            previous["paid_on"],
            reference,
            None,
            corrects=pid,
        )


@router.get("/companies/{tid}/subscription")
def subscription(tid: int, user=Depends(identity)):
    with db() as c:
        t = tenant(c, tid)
        member(c, user, owner=True)
        plan = c.execute(
            "select name,max_resources,monthly,annual from plans where id=%s",
            (t["plan_id"],),
        ).fetchone()
        used = c.execute(
            "select count(*) as total from resources where published"
        ).fetchone()["total"]
        payments = c.execute("""select p.id,p.amount,p.paid_on,p.created_at,p.corrects,r.payment_id is not null as reversed
          from payments p left join reversals r on (r.tenant_id,r.payment_id)=(p.tenant_id,p.id)
          order by p.id desc limit 24""").fetchall()
        return {
            "status": t["status"],
            "balance": balance(c, t),
            "plan": plan["name"],
            "price": plan[t["cadence"]],
            "cadence": t["cadence"],
            "paid_until": t["paid_until"],
            "grace_days": t["grace_days"],
            "resources": used,
            "max_resources": plan["max_resources"],
            "payments": payments,
        }


@router.get("/admin/{tid}/ledger")
def ledger(tid: int, user=Depends(identity)):
    operator(user)
    with db() as c:
        t = tenant(c, tid)
        return {
            "balance": balance(c, t),
            "payments": c.execute("""select p.id,p.reference,p.corrects,p.amount,p.paid_on,p.actor,p.created_at,p.previous_until,
          r.reason,r.actor as reversed_by,r.created_at as reversed_at from payments p left join reversals r
          on (p.tenant_id,p.id)=(r.tenant_id,r.payment_id) order by p.id desc""").fetchall(),
            "periods": c.execute(
                "select * from allocations order by starts,payment_id"
            ).fetchall(),
            "audit": c.execute(
                "select * from audit where action in ('PAYMENT','CORRECTION','REVERSAL','CREATE') order by id desc limit 100"
            ).fetchall(),
        }


class Review(BaseModel):
    event_id: UUID
    channel: Literal["local", "push", "email", "phone"]
    decision: Literal["SENT", "SKIPPED"]


@router.get("/admin/{tid}/deliveries")
def pending_review(tid: int, user=Depends(identity)):
    operator(user)
    with db() as c:
        tenant(c, tid)
        return c.execute(
            "select event_id,channel,outcome,updated_at from deliveries where outcome='UNKNOWN' order by updated_at limit 100"
        ).fetchall()


@router.post("/admin/{tid}/deliveries")
def review(tid: int, data: Review, user=Depends(identity)):
    operator(user)
    with db() as c:
        tenant(c, tid)
        if not c.execute(
            "update deliveries set outcome=%s,updated_at=now() where event_id=%s and channel=%s and outcome='UNKNOWN' returning event_id",
            (data.decision, data.event_id, data.channel),
        ).fetchone():
            raise HTTPException(409, "La entrega ya se revisó o no existe")
        c.execute(
            "insert into delivery_reviews(tenant_id,event_id,channel,actor,decision) values(%s,%s,%s,%s,%s)",
            (tid, data.event_id, data.channel, user["sub"], data.decision),
        )
        audit(
            c,
            tid,
            user["sub"],
            "DELIVERY_REVIEW",
            event_id=str(data.event_id),
            decision=data.decision,
            channel=data.channel,
        )
        return {"ok": True}
