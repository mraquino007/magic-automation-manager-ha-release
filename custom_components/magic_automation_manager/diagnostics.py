"""Volatile owner diagnostics. Only validated, display-safe fields cross the admin API."""
from datetime import UTC, datetime
import re

FIELDS = {"v", "battery", "charging", "wifi", "room", "manual", "revision", "sha256"}


def validate(data):
    if type(data) is not dict or data.keys() != FIELDS:
        raise ValueError("Unexpected diagnostic fields")
    for key, low, high in (("v", 1, 1), ("battery", -1, 100), ("room", -1, 15),
                           ("revision", 0, 2147483647)):
        if type(data[key]) is not int or not low <= data[key] <= high:
            raise ValueError("Invalid diagnostic number")
    if any(type(data[k]) is not bool for k in ("charging", "wifi", "manual")):
        raise ValueError("Invalid diagnostic flag")
    digest = data["sha256"]
    if type(digest) is not str or not re.fullmatch("[a-f0-9]{64}" if data["revision"] else "", digest):
        raise ValueError("Invalid diagnostic profile")
    return data


def stamp():
    return datetime.now(UTC).isoformat(timespec="seconds")


class Monitor:
    """One adopted relationship, bounded to the last observation."""

    def __init__(self):
        self.contact = self.sync = self.failure = self.recovered = None
        self.firmware = self.sample = self.applied = None
        self.received = self.last = float("-inf")

    def fail(self, reason):
        self.failure = reason
        self.recovered = None

    def observe(self, item, record, now, data=None, *, live=False):
        self.contact = stamp()
        self.last = now
        if self.firmware != item.firmware:
            self.sample = self.applied = self.sync = None
        self.firmware = item.firmware
        layout = record.get("layout")
        if data is not None:
            self.sample = validate(data).copy()
            self.received = now
            self.applied = data["revision"]
            if layout and (layout["revision"], layout["sha256"]) != (data["revision"], data["sha256"]):
                self.fail("profile")
                return
            if not layout and self.applied:
                self.fail("profile")
                return
        elif live:
            self.applied = layout["revision"]
        # A fallback probe cannot prove the climate session has recovered.
        if self.failure == "sync" and not live:
            return
        if layout and (live or data is not None):
            self.sync = self.contact
        if self.failure:
            self.recovered = self.contact
            self.failure = None

    def public(self, record, now, online, labels):
        layout = record.get("layout")
        sample = self.sample
        stale = not online or now - self.received >= 20
        failure = self.failure
        room = None
        if sample and layout:
            if (layout["revision"], layout["sha256"]) != (sample["revision"], sample["sha256"]):
                failure = "profile"
            elif sample["room"] >= 0:
                names = labels() if labels else ()
                if sample["room"] < len(names):
                    room = names[sample["room"]]
                else:
                    failure = "profile"
        return dict(contact=self.contact, sync=self.sync, recovered=self.recovered,
                    failure=failure, revision=self.applied, expected=layout["revision"] if layout else None,
                    state="missing" if not sample else "stale" if stale or failure else "current",
                    expires=max(0, int((20 - (now - self.last)) * 1000)) if online and self.contact else 0,
                    room=room, battery=sample["battery"] if sample else None,
                    charging=sample["charging"] if sample else None,
                    wifi=sample["wifi"] if sample else None,
                    manual=sample["manual"] if sample else None)
