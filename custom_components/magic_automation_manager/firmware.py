"""Local signed firmware for the adopted Mini. No URLs or user-provided paths."""
import asyncio
import hashlib
import json
from pathlib import Path
import re
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from . import adoption_wire, ota_trust
from .discovery_contract import DIAGNOSTIC_FIRMWARE
from .adoption import _selected, ambiguous
from .ota_trust import PUBLIC


def verify_release(key, line, data):
    """Production packages must match an independently approved exact artifact."""
    if ota_trust.PRODUCTION_PIN is None:
        return
    fingerprint = hashlib.sha256(key.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )).hexdigest()
    digest = hashlib.sha256(line)
    digest.update(data)
    if (not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1)
            or fingerprint != ota_trust.PRODUCTION_PIN
            or fingerprint == "15e7572ee0c0105da808c09e33ff3d8784ea55b52d1e09619d816b58317e2c77"
            or not line.startswith(b"mini1u35:")
            or digest.hexdigest() not in ota_trust.APPROVED_PACKAGES
            or PUBLIC not in data):
        raise ValueError("Unapproved production package")


def package(root):
    with (Path(root) / ".mam-ota-v1.pkg").open("rb") as stream:
        line = stream.readline(400)
        data = stream.read(4194305)
    match = re.fullmatch(rb"(mini1(?:u35)?:([1-9][0-9]{0,8}):([1-9][0-9]{0,6}):([a-f0-9]{64}):([a-f0-9]{64})):([a-f0-9]{16,144})\n", line)
    if not match or not 256 <= len(data) <= 4194304:
        raise ValueError("Invalid package")
    manifest, build, size, digest, elf, signature = match.groups()
    key = serialization.load_pem_public_key(PUBLIC)
    verify_release(key, line, data)
    key.verify(bytes.fromhex(signature.decode()), manifest, ec.ECDSA(hashes.SHA256()))
    if (len(data) != int(size) or hashlib.sha256(data).hexdigest() != digest.decode()
            or data[176:208].hex() != elf.decode() or data[0] != 233 or data[12:14] != b'\x09\x00'
            or data[80:112].split(b'\x00')[0] != b"mb_mini"):
        raise ValueError("Image mismatch")
    return int(build), elf.decode(), line[:-1].decode(), data


def validate(status):
    if (status.get("profile") != "mini1" or type(status.get("schema")) is not int
            or status["schema"] != 1 or status.get("confirmed") is not True
            or type(status.get("build")) is not int or not 0 < status["build"] < 10**9
            or type(status.get("slot")) is not int or status["slot"] not in (0, 1)
            or type(status.get("battery")) is not int or not 0 <= status["battery"] <= 100
            or not re.fullmatch("[0-9a-f]{64}", status["elf"])):
        raise ValueError("Unconfirmed device")


def eligible(status, build):
    return status["build"] < build and status["battery"] >= 10


def production_route(status, candidate):
    """Only a confirmed production source may install the next approved build."""
    if ota_trust.PRODUCTION_PIN is not None:
        routes = {
            1406: ((1405, 0), (1406, 1)),
            1407: ((1406, 1), (1407, 0)),
            # Upgrade from QA slot A. A fresh USB installation also runs in A.
            1501: ((1407, 0), (1501, 0), (1501, 1)),
        }
        if (status["build"], status["slot"]) not in routes.get(candidate, ()):
            raise ValueError("Unsupported production route")


def profile_stamp(product, record, manifest, candidate, image_elf):
    from .control_profile import BUILDS, validate_mapping

    unified = manifest.startswith("mini1u35:")
    if unified != ("unified" in record):
        raise ValueError("Wrong package family")
    if not unified:
        return None
    mapping = record["unified"]
    validate_mapping(product, record, mapping)
    layout = record["layout"]
    target_version = "1.0.0" if candidate == 1501 else "0.0.6-dev"
    allowed = (1406, 1407, 1501) if ota_trust.PRODUCTION_PIN is not None else (803, 1001, 1002)
    if (candidate not in allowed or BUILDS.get((target_version, candidate, image_elf)) != mapping["hardware"]
            or layout["phase"] != "applied" or layout["revision"] != mapping["profile"]["revision"]
            or layout["sha256"] != mapping["sha256"]):
        raise ValueError("Incompatible image or profile")
    return [record["attempt"], layout["revision"], layout["sha256"]]


def check_profile(record, version, status, publication):
    from .control_profile import BUILDS, PROFILES
    from .control_delivery import limits_for, matches

    hardware = record["unified"]["hardware"]
    sources = (1405, 1406, 1407, 1501) if ota_trust.PRODUCTION_PIN is not None else (802, 803, 1001, 1002)
    if (status["build"] not in sources
            or BUILDS.get((version, status["build"], status["elf"])) != hardware
            or limits_for(publication, hardware) != PROFILES[hardware]
            or publication["phase"] != "active" or publication["epoch"] != publication["active"]
            or not matches(publication, record["layout"])):
        raise ValueError("Profile verification failed")


async def update(hass, state, secret, msg, authorized, audit):
    if "keys" in msg or "display" in msg:
        raise ValueError("Mixed actions")
    owner = state["adoption"]
    discovery = state["discovery"]
    async with owner.manage(secret, msg["target"], authorized) as product:
        audit.target(product, "firmware")
        record = owner.records[product]
        if "transfer" in record:
            raise ValueError("Unified profile requires a compatible operation")
        if owner.updating:
            raise ValueError("Update busy")
        owner.disconnect(product)
        owner.updating.add(product)
    try:
        async def check():
            await owner._check(authorized)
            if owner.records.get(product) is not record or state.get("discovery") is not discovery:
                raise PermissionError()

        async def probe():
            await check()
            rows = discovery.snapshot()
            item = _selected(rows, product)
            if item.firmware not in DIAGNOSTIC_FIRMWARE or not item.owned or ambiguous(rows, item):
                raise ValueError("Unsupported device")
            await discovery.validate_route(item)
            code, status, pin = await hass.async_add_executor_job(
                adoption_wire.request, item.address, record["pair"], "config/fw-status", {}, record["pin"])
            if code != 200 or pin != record["pin"]:
                raise ValueError("Update unavailable")
            validate(status)
            production_route(status, build)
            await check()
            if binding:
                code, pub, pin = await hass.async_add_executor_job(
                    adoption_wire.request, item.address, record["pair"], "config/pub-status", {}, record["pin"])
                await check()
                if code != 200 or pin != record["pin"] or type(pub) is not dict:
                    raise ValueError("Missing profile")
                check_profile(record, item.firmware, status, pub)
                if binding != profile_stamp(product, record, manifest, build, elf):
                    raise ValueError("Profile changed")
            return item, status

        build, elf, manifest, data = await hass.async_add_executor_job(package, hass.config.path())
        binding = profile_stamp(product, record, manifest, build, elf)
        item, before = await probe()
        old = before["build"]
        stamp = hashlib.sha256(json.dumps([manifest, record["pin"], msg["target"], old,
                                         before["slot"], before["elf"], binding]).encode()).hexdigest()
        result = dict(active=old, candidate=build, battery=before["battery"], stamp=stamp,
                      phase="current" if old == build and elf == before["elf"] else "unavailable")
        if eligible(before, build):
            result["phase"] = "available"
        audit.fields.update(prior=old, candidate=build,
                            profile=record.get("layout", {}).get("revision", 0))
        if msg["firmware"] == "status":
            await audit.record(result["phase"], observed=old)
            return result
        if msg["firmware"] != "install" or msg.get("stamp") != stamp or result["phase"] != "available":
            raise ValueError("Review required")
        await audit.begin(requested=build)
        await check()
        loop = asyncio.get_running_loop()

        def authorize():
            asyncio.run_coroutine_threadsafe(check(), loop).result(timeout=5)

        try:
            await hass.async_add_executor_job(adoption_wire.push_firmware, item.address,
                                               record["pair"], record["pin"], manifest, data, authorize)
        except PermissionError:
            await audit.record("denied")
            raise
        except ValueError:
            await audit.record("failed")
            raise
        except Exception:
            await audit.record("unconfirmed")
        else:
            await audit.record("pending")
        # A dropped reply can mean reboot. Never resend automatically.
        for _ in range(18):
            await asyncio.sleep(4)
            await check()
            try:
                _, now = await probe()
            except PermissionError:
                raise
            except Exception:
                continue
            if now["build"] == build and now["elf"] == elf and now["slot"] == 1-before["slot"]:
                await audit.record("applied", observed=build)
                return dict(active=build, candidate=build, phase="applied")
        await audit.record("unverified")
        return dict(candidate=build, phase="unknown")
    finally:
        owner.updating.discard(product)
