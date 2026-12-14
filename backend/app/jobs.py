import json
import logging
import os
import time
from datetime import UTC, datetime

import boto3
import httpx

from .appointments import expire
from .channels import InvalidDevice, receipts, send
from .db import DEMO, db, scope, tenant

log = logging.getLogger(__name__)


def deliver(tid, eid):
    with db() as c:
        scope(c, tid)
        a = c.execute(
            """select o.kind,o.version as expected,a.status,a.version,a.start_at,t.zone,t.name,
            case when x.verified then x.email end as email,case when x.verified then x.phone end as phone,case when x.push_enabled then x.push end as push,a.customer from outbox o join appointments a on (a.tenant_id,a.id)=(o.tenant_id,o.appointment_id)
            join tenants t on t.id=a.tenant_id left join contacts x on (x.tenant_id,x.subject)=(a.tenant_id,a.customer)
            where o.id=%s""",
            (eid,),
        ).fetchone()
        if not a:
            return
        channels = (
            ["local"] if DEMO else [key for key in ("email", "phone", "push") if a[key]]
        )
    failed = False
    for channel in channels:
        with db() as c:
            scope(c, tid)
            recorded = c.execute(
                """insert into deliveries(tenant_id,event_id,channel,outcome) values(%s,%s,%s,'PROCESSING')
                on conflict(tenant_id,event_id,channel) do update set attempts=deliveries.attempts+1,outcome='PROCESSING',
                updated_at=now() where deliveries.outcome='FAILED' returning attempts""",
                (tid, eid, channel),
            ).fetchone()
            if not recorded:
                continue
            current = c.execute(
                """select a.version,a.status,a.start_at,a.hold_expires_at from appointments a join outbox o
                on (a.tenant_id,a.id)=(o.tenant_id,o.appointment_id) where o.id=%s for share of a""",
                (eid,),
            ).fetchone()
            provider_id = None
            if channel != "local":
                contact = c.execute(
                    "select email,phone,push,verified,push_enabled from contacts where subject=%s for share",
                    (a["customer"],),
                ).fetchone()
                if (
                    not contact
                    or not contact["push_enabled" if channel == "push" else "verified"]
                    or a[channel] != contact[channel]
                ):
                    c.execute(
                        "update deliveries set outcome='SKIPPED' where event_id=%s and channel=%s",
                        (eid, channel),
                    )
                    continue
            if (
                current["version"] != a["expected"]
                or (
                    current["status"] == "PENDING"
                    and current["hold_expires_at"] <= datetime.now(UTC)
                )
                or (
                    a["kind"] == "REMINDER"
                    and (
                        current["status"] != "CONFIRMED"
                        or current["start_at"] <= datetime.now(UTC)
                    )
                )
            ):
                outcome = "SKIPPED"
            else:
                try:
                    provider_id = send(channel, a, str(eid))
                    outcome = "TICKET" if channel == "push" else "SENT"
                except InvalidDevice:
                    c.execute(
                        "update contacts set push=null,push_enabled=false where subject=%s and push=%s",
                        (a["customer"], a["push"]),
                    )
                    outcome = "INVALID"
                except (TimeoutError, httpx.TimeoutException):
                    outcome = "UNKNOWN"
                except Exception as exc:
                    log.error(
                        "event_id=%s channel=%s error=%s",
                        eid,
                        channel,
                        type(exc).__name__,
                    )
                    outcome = "FAILED"
            c.execute(
                "update deliveries set outcome=%s,provider_id=%s where event_id=%s and channel=%s",
                (outcome, provider_id, eid, channel),
            )
        if outcome == "FAILED":
            failed = True
    if failed:
        raise RuntimeError("Error de entrega")


def worker(event, context):
    failures = []
    for record in event["Records"]:
        try:
            data = json.loads(record["body"])
            deliver(data["tid"], data["id"])
        except Exception:
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}


def reconcile(tid):
    with db() as c:
        scope(c, tid)
        pending = c.execute("""select d.event_id,d.provider_id,d.updated_at,a.customer from deliveries d
           join outbox o on (d.tenant_id,d.event_id)=(o.tenant_id,o.id)
           join appointments a on (o.tenant_id,o.appointment_id)=(a.tenant_id,a.id)
           where d.outcome='TICKET' and d.channel='push' and d.updated_at<=now()-interval '15 minutes'
           order by d.updated_at limit 100""").fetchall()
    if not pending:
        return
    results = receipts([item["provider_id"] for item in pending])
    with db() as c:
        scope(c, tid)
        for item in pending:
            receipt = results.get(item["provider_id"])
            if (
                not receipt
                and (datetime.now(UTC) - item["updated_at"]).total_seconds() < 86400
            ):
                continue
            outcome = "SENT" if receipt and receipt.get("status") == "ok" else "UNKNOWN"
            if (
                receipt
                and receipt.get("details", {}).get("error") == "DeviceNotRegistered"
            ):
                outcome = "INVALID"
                c.execute(
                    "update contacts set push=null,push_enabled=false where subject=%s and push_registered_at<=%s",
                    (item["customer"], item["updated_at"]),
                )
            c.execute(
                "update deliveries set outcome=%s,updated_at=now() where event_id=%s and channel='push' and outcome='TICKET'",
                (outcome, item["event_id"]),
            )


def run(event=None, context=None):
    with db() as c:
        ids = [t["id"] for t in c.execute("select id from tenants")]
    sqs = None if DEMO else boto3.client("sqs")
    for tid in ids:
        with db() as c:
            t = tenant(c, tid, lock=True)
            expire(c, tid)
            if (
                t["status"] in ("ACTIVE", "TRIAL", "PAST_DUE")
                and t["paid_until"] <= t["today"]
            ):
                status = (
                    "SUSPENDED"
                    if (t["today"] - t["paid_until"]).days >= t["grace_days"]
                    else "PAST_DUE"
                )
                c.execute("update tenants set status=%s where id=%s", (status, tid))
        with db() as c:
            scope(c, tid)
            events = c.execute("""select id from outbox where available_at<=now() and published_at is null
                order by available_at limit 50 for no key update skip locked""").fetchall()
            for row in events:
                eid = str(row["id"])
                if DEMO:
                    deliver(tid, eid)
                else:
                    sqs.send_message(
                        QueueUrl=os.environ["QUEUE_URL"],
                        MessageBody=json.dumps({"tid": tid, "id": eid}),
                    )
                c.execute("update outbox set published_at=now() where id=%s", (eid,))
        if not DEMO:
            try:
                reconcile(tid)
            except Exception:
                log.error("push_receipt_error tenant_id=%s", tid)


if __name__ == "__main__":
    if not DEMO:
        raise RuntimeError("Solo para desarrollo local")
    while True:
        try:
            run()
        except Exception:
            log.exception("Falló el ciclo de tareas")
        time.sleep(30)
