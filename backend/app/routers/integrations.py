"""Read-only Canvas import and portable, course-specific iCalendar export."""

from datetime import datetime, timezone, timedelta
from hashlib import sha256
from urllib.parse import urlparse, urljoin
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import re

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, SecretStr, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import StudyTask
from app.routers.study import deadlines, tasks

router = APIRouter(prefix="/api", tags=["integrations"])


class Canvas(BaseModel):
    url: str = Field(max_length=500)
    token: SecretStr
    timezone: str = "UTC"


def fetch_assignments(host, course, token):
    path = f"/api/v1/courses/{course}/assignments"
    url = f"https://{host}{path}?per_page=100"
    results = {}
    with httpx.Client(
        headers={"Authorization": "Bearer " + token}, timeout=20, follow_redirects=False
    ) as client:
        for _ in range(100):
            parts = urlparse(url)
            if parts.scheme != "https" or parts.netloc != host or parts.path != path:
                raise HTTPException(
                    502, "Canvas returned an unexpected pagination link."
                )
            response = client.get(url)
            if response.status_code in (401, 403, 404):
                raise HTTPException(
                    422,
                    "Check the Canvas course URL, token and assignment permissions.",
                )
            response.raise_for_status()
            for entry in response.json():
                results[int(entry["id"])] = entry
            link = response.links.get("next")
            if not link:
                return results
            url = urljoin(url, link["url"])
    raise HTTPException(502, "Canvas pagination exceeded 100 pages.")


@router.post("/canvas/import")
def import_canvas(body: Canvas, db: Session = Depends(get_db)):
    match = re.fullmatch(
        r"https://([a-z0-9.-]+)/courses/(\d+)(?:/[^?#]*)?(?:[?#].*)?", body.url.strip()
    )
    if not match:
        raise HTTPException(422, "Paste the HTTPS URL of your Canvas course.")
    host, course = match.groups()
    if not re.fullmatch(
        r"[a-z0-9-]+\.instructure\.com", host
    ) and host not in get_settings().canvas_hosts.split(","):
        raise HTTPException(
            422,
            "Add your school's exact Canvas hostname to CANVAS_HOSTS in .env first.",
        )
    token = body.token.get_secret_value().strip()
    if not token or not token.isascii() or not token.isprintable():
        raise HTTPException(422, "Enter a valid Canvas token.")
    try:
        zone = ZoneInfo(body.timezone)
        data = fetch_assignments(host, course, token)
        existing = {t.external_id: t for t in tasks(db) if t.origin == "canvas"}
        for uid, entry in data.items():
            key = sha256(f"{host}/{course}/{uid}".encode()).hexdigest()
            task = existing.get(key) or StudyTask(
                origin="canvas", external_id=key, minutes=0
            )
            task.title = entry["name"][:255]
            due = (
                datetime.fromisoformat(entry["due_at"]) if entry.get("due_at") else None
            )
            task.day = due.astimezone(zone).date() if due else None
            task.due_at = (
                due.astimezone(timezone.utc).replace(tzinfo=None) if due else None
            )
            db.add(task)
        db.commit()
        return {"count": len(data)}
    except (httpx.HTTPError, ValueError, TypeError, KeyError, ZoneInfoNotFoundError):
        raise HTTPException(
            502,
            "Could not read Canvas assignments. Check your institution and try again.",
        ) from None


def fold_line(value):
    line = bytearray()
    for char in value:
        encoded = char.encode()
        if len(line) + len(encoded) > 75:
            yield line.decode()
            line = bytearray(b" ")
        line.extend(encoded)
    yield line.decode()


def escape(text):
    return (
        text.replace("\\", "\\\\")
        .replace("\r", "")
        .replace("\n", "\\n")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )


@router.get("/calendar.ics")
def calendar(db: Session = Depends(get_db)):
    course = db.info.get("course_id", 1)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Course Copilot//Study Calendar//EN",
    ]
    events = [
        (f"task-{t.id}", t.title, t.day, t.due_at)
        for t in tasks(db)
        if t.day and not t.done
    ]
    for event in deadlines(db):
        key = sha256(f"{event['day']}-{event['title']}".encode()).hexdigest()
        events.append((key, event["title"], event["day"], None))
    for uid, title, day, due in dict.fromkeys(events):
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{course}-{uid}@course-copilot",
                f"DTSTAMP:{stamp}",
                "SUMMARY:" + escape(title),
            ]
        )
        if due:
            lines.append(f"DTSTART:{due:%Y%m%dT%H%M%SZ}")
        else:
            lines.extend(
                [
                    f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
                    f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
                ]
            )
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    content = "\r\n".join(part for line in lines for part in fold_line(line)) + "\r\n"
    return Response(
        content,
        media_type="text/calendar",
        headers={"Content-Disposition": f'attachment; filename="course-{course}.ics"'},
    )
