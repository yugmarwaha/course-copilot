"""Bounded, process-local snapshots. Database revisions coordinate all writers."""

from collections import OrderedDict
from threading import Lock
from functools import lru_cache
from hashlib import sha256

from fastapi import Response
from pydantic import TypeAdapter


class Recent:
    def __init__(self, limit):
        self.limit = limit
        self.entries = OrderedDict()
        self.lock = Lock()

    def get(self, key):
        with self.lock:
            if key in self.entries:
                self.entries.move_to_end(key)
                return self.entries[key]

    def put(self, key, value):
        with self.lock:
            self.entries[key] = value
            self.entries.move_to_end(key)
            if len(self.entries) > self.limit:
                self.entries.popitem(last=False)


# Only cache validated, serialized public DTOs. Never retain a session or ORM row.
_responses = Recent(16)


@lru_cache(maxsize=32)
def _codec(schema):
    return TypeAdapter(schema)


def snapshot(db, name, schema, build):
    if "revision" not in db.info:
        return build()
    key = (db.get_bind(), db.info["course_id"], name, db.info["revision"])
    entry = _responses.get(key)
    if entry is None:
        codec = _codec(schema)
        raw = codec.dump_json(codec.validate_python(build()))
        tag = f'"{db.info["course_id"]}-{sha256(raw).hexdigest()}"'
        entry = (tag, raw)
        if len(raw) <= 2_000_000:
            _responses.put(key, entry)
    tag, raw = entry
    headers = {"Cache-Control": "private, no-store", "ETag": tag, "Vary": "X-Course-Id"}
    if db.info.get("if_none_match") == tag:
        return Response(status_code=304, headers=headers)
    return Response(content=raw, media_type="application/json", headers=headers)
