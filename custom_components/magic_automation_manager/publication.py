"""Reviewed control layouts only. Never accept a client path or payload."""
import base64
from hashlib import sha256
from pathlib import Path
import re

PACKAGES = {
    "lighting": "aee6339902fa6b2e2ca4fbf68720539656cec781c328acbbdbe98400e12a2d40",
    "standard": "f60a8bae399a3c871df86259f1ffd6388353ea75a909ecc5b577bf5ea0c8285d",
    "amber": "fb1241a3ff87de6a84a0dfac8ce4da638728bf4b895f014073ad295d8570d205",
}

# Read-only compatibility for previously published displays.
LEGACY_PACKAGES = {
    "lighting": "46408088bfa77b234df1d838f46a8fdf760341c225b3f1a8c712171e167e25c8",
    "standard": "d04a0ff55ee8812c6d37c7c1ad41946c9d2dd267cddc12aafa465fe745bf24a2",
    "amber": "bef7bd5ccdaad129977c8e74046698a36468b3e9a621d09ef0f059117765c30e",
}


def package(name, *, legacy=False):
    expected = (LEGACY_PACKAGES if legacy else PACKAGES)[name]
    if legacy:
        name = "legacy_" + name
    with Path(__file__).with_name("layouts").joinpath(name + ".c04").open("rb") as f:
        data = f.read(4129)
    if (not 32 < len(data) <= 4128 or data[:32].hex() != expected
            or sha256(data[32:]).hexdigest() != expected):
        raise ValueError("Unreviewed package")
    return data


def blocks(data):
    if not 0 < len(data) <= 4128:
        raise ValueError("Size limit")
    for offset in range(0, len(data), 576):
        yield offset, data[offset:offset+576]


async def publish(hass, call, msg, stamp, unchanged, audit=None, *, target=None):
    info = await call("ui-status", {})
    epoch, active, digest = info["epoch"], info["active"], info["sha256"]
    if (info.get("schema") != 1 or type(epoch) is not int or type(active) is not int
            or not 0 <= active <= epoch <= 2147483647 or not re.fullmatch("[0-9a-f]{64}", digest)
            or not unchanged()):
        raise ValueError("Invalid display status")
    current = next((k for k, v in (*PACKAGES.items(), *LEGACY_PACKAGES.items()) if v == digest), "unknown")
    lamp = target() if type(info.get("session")) is int and info["session"] == 4 and target else None
    review = sha256(repr((stamp, epoch, active, digest, PACKAGES, lamp)).encode()).hexdigest()
    status = dict(display=current, revision=active, epoch=epoch, stamp=review,
                  phase="fallback" if active < epoch else "applied",
                  lighting=lamp is not None, output=lamp)
    name = msg["display"]
    if name == "status":
        if audit:
            await audit.record(status["phase"] if current != "unknown" else "unverified",
                               observed=active, component=current)
        return status
    if (msg.get("stamp") != review or name not in PACKAGES
            or (name == "lighting" and not lamp)):
        raise ValueError("Review changes first")
    if digest == PACKAGES[name]:
        if audit:
            await audit.record("unchanged", observed=active, component=current)
        return {**status, "unchanged": True}
    data = await hass.async_add_executor_job(package, name)
    sig = dict(revision=epoch+1, sha256=PACKAGES[name])
    if epoch == 2147483647 or not unchanged():
        raise ValueError("Stale review")
    if audit:
        await audit.begin(prior=active, requested=epoch+1, previous=current, component=name)
        if not unchanged():
            raise ValueError("Stale review")
    try:
        result = await call("ui-begin", {**sig, "size": len(data)})
        if type(result["offset"]) is not int or result["offset"] != 0:
            raise ValueError("Unexpected start")
        for offset, part in blocks(data):
            result = await call("ui-chunk", {**sig, "offset": offset,
                                             "data": base64.b64encode(part).decode()})
            if type(result["offset"]) is not int or result["offset"] != offset+len(part):
                raise ValueError("Incomplete")
        if not unchanged():
            raise ValueError("Inventory changed")
    except Exception:
        try:
            await call("ui-abort", sig)
        except Exception:
            pass
        if audit:
            await audit.record("failed")
        raise
    # No write retries after this point. Only a fresh boot status confirms activation.
    try:
        reply = await call("ui-commit", sig)
        ready = reply.get("ready") is True
    except PermissionError:
        raise
    except Exception:
        ready = False
    if audit:
        await audit.record("pending" if ready else "unverified")
    return dict(phase="pending" if ready else "uncertain", display=name, revision=epoch+1)
