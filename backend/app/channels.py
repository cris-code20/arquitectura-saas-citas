import json
import os
from zoneinfo import ZoneInfo

import boto3
import httpx
from botocore.config import Config
from botocore.exceptions import ReadTimeoutError


class InvalidDevice(Exception):
    pass


def receipts(ids):
    response = httpx.post(
        "https://exp.host/--/api/v2/push/getReceipts", json={"ids": ids}, timeout=5
    )
    response.raise_for_status()
    return response.json()["data"]


provider_config = Config(
    connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 1}
)

LABELS = {
    "PENDING": "pendiente",
    "CONFIRMED": "confirmada",
    "CANCELLED": "cancelada",
    "EXPIRED": "vencida",
    "REJECTED": "rechazada",
    "COMPLETED": "finalizada",
    "NO_SHOW": "sin asistencia",
    "REMINDER": "próxima",
}


def send(channel, a, eid):
    if channel == "local":
        return "demo-" + eid
    when = a["start_at"].astimezone(ZoneInfo(a["zone"])).strftime("%d/%m/%Y %H:%M")
    message = f"{a['name']} · Cita {LABELS[a['kind']]} · {when}"
    try:
        if channel == "email":
            return boto3.client("ses", config=provider_config).send_email(
                Source=os.environ["SES_FROM"],
                Destination={"ToAddresses": [a["email"]]},
                Message={
                    "Subject": {"Data": "Tu cita"},
                    "Body": {"Text": {"Data": message}},
                },
            )["MessageId"]
        if channel == "phone":
            template = {
                "name": os.environ["WA_TEMPLATE"],
                "language": {"code": "es"},
                "components": [
                    {"type": "body", "parameters": [{"type": "text", "text": message}]}
                ],
            }
            body = {
                "messaging_product": "whatsapp",
                "to": a["phone"].lstrip("+"),
                "type": "template",
                "template": template,
            }
            return boto3.client(
                "socialmessaging", config=provider_config
            ).send_whatsapp_message(
                originationPhoneNumberId=os.environ["WA_ID"],
                metaApiVersion=os.environ["WA_VERSION"],
                message=json.dumps(body).encode(),
            )["messageId"]
        if channel == "push":
            response = httpx.post(
                "https://exp.host/--/api/v2/push/send",
                json={"to": a["push"], "body": message, "data": {"event_id": eid}},
                timeout=5,
            )
            response.raise_for_status()
            ticket = response.json()["data"]
            if ticket.get("details", {}).get("error") == "DeviceNotRegistered":
                raise InvalidDevice()
            return ticket["id"]
    except ReadTimeoutError as exc:
        raise TimeoutError from exc
