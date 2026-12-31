"""Owner-pinned unified publication, including recovery after a lost commit receipt."""
import base64
import re

from . import adoption_wire as wire, firmware, publication
from .adoption import _selected, ambiguous
from .configuration import digest, encode
from .control_profile import BUILDS, PROFILES, MAX_REV, compile_selection, editor, require, saved_layout


def limits_for(status, hardware):
    ceilings = PROFILES[hardware]
    require(set(status) == set(ceilings) | {
        "hw","v","schema","sync","phase","epoch","active","sha256","base"})
    require(status["hw"] == hardware and all(type(status[k]) is int and status[k] == n
            for k,n in (("v",1),("schema",3),("sync",5))))
    limits = {k:status[k] for k in ceilings}
    require(all(type(n) is int and 0 < n <= ceilings[k] for k,n in limits.items()))
    require(type(status["active"]) is int and type(status["epoch"]) is int
            and 0 <= status["active"] <= status["epoch"] <= MAX_REV
            and re.fullmatch("[a-f0-9]{64}", status["base"])
            and re.fullmatch("[a-f0-9]{64}" if status["active"] else "", status["sha256"]))
    return limits


def matches(status, sig):
    return (status["active"], status["sha256"]) == (sig["revision"], sig["sha256"])


def outcome(status, sig, old):
    phase = status["phase"]
    if phase in ("receiving", "staged"):
        return "wait"
    if phase == "rolled_back" and matches(status, old):
        return "rollback"
    if matches(status, sig):
        return {"trial":"confirm", "active":"applied"}.get(phase, "blocked")
    return "blocked"


def inputs(hass, product, record, english):
    from .live_climate import policy_path, read_timer_files, read_v4_files

    packages = {name:publication.package(name, legacy=not english) for name in ("lighting", "standard")}
    # A pending transfer must be confirmed against its original layout.
    if record.get("transfer"):
        mapping = record["transfer"]["mapping"]
        packages[mapping["display"]] = saved_layout(mapping)
    if record.get("unified") or not record.get("layout"):
        return packages, ({}, [], {})
    path = policy_path(hass.config.path(".mam-climate-dev"), product)
    grants, timers = read_timer_files(path)
    return packages, (grants, timers, read_v4_files(path)[1])


async def operate(hass, state, secret, msg, authorized, inventory, audit):
    owner = state["adoption"]
    target, tx = msg["target"], msg["transaction_id"]
    op = msg["type"].rsplit("/",1)[1]
    async with owner.manage(secret, target, authorized) as product:
        require(product not in owner.updating)
        record = owner.records[product]
        pending = record.get("transfer")
        previous = record.get("layout") or dict(revision=0, sha256="")
        request_id = digest(encode([target, msg.get("stamp"), msg.get("selection"),
                                    msg.get("contexts"), msg.get("removed")]))
        receipt = record.get("receipt", {})
        if op == "publish" and receipt.get("tx") == tx:
            require(receipt["request"] == request_id)
            return dict(phase=receipt["phase"], revision=receipt["revision"])
        if pending and op == "editor":
            return dict(phase="pending")
        if pending and op == "publish":
            require(pending["tx"] == tx and pending["request"] == request_id)
            return dict(phase="pending")
        require((op == "check") == bool(pending))
        discovery = state["discovery"]

        def peer():
            rows = discovery.snapshot()
            selected = _selected(rows, product)
            require(selected.owned and not ambiguous(rows, selected))
            return selected

        item = peer()

        async def guard():
            await owner._check(authorized)
            require(state.get("ready") and state.get("discovery") is discovery and peer() == item
                    and owner.records.get(product) is record)

        async def call(name, body, before=None):
            await guard()
            if before is not None:
                before()
            code, result, pin = await hass.async_add_executor_job(
                wire.request, item.address, record["pair"], "config/"+name, body, record["pin"])
            await guard()
            require(code == 200 and pin == record["pin"] and type(result) is dict)
            return result

        hardware = None
        if any(version == item.firmware for version, _, _ in BUILDS):
            owner.disconnect(product)
            await discovery.validate_route(item)
            try:
                info = await call("fw-status", {})
                firmware.validate(info)
                hardware = BUILDS.get((item.firmware, info["build"], info["elf"]))
            except (ValueError, OSError, KeyError, TypeError):
                await guard()
        english = bool(hardware and info["build"] in (1001, 1002, 1301, 1405, 1406, 1407, 1501))
        status = await call("pub-status", {}) if hardware else None
        limits = limits_for(status, hardware) if status else None
        if limits:
            require(status["phase"] in ("empty","legacy","active","rolled_back") or pending)
            if not pending:
                require(matches(status, previous) and status["epoch"] < MAX_REV)
        packages, files = await hass.async_add_executor_job(inputs, hass, product, record, english)
        await guard()

        def review():
            return editor(hass, state, product, secret, target, inventory, files, status, dimming=bool(hardware and info["build"] in (1301, 1405, 1406, 1407, 1501)))

        if op == "editor":
            view, _ = review()
            return dict(**view, phase="review" if limits else "legacy", limits=limits,
                        legacy="unified" not in record, revision=previous["revision"])
        require(limits is not None)
        audit.target(product, "publish_controls" if op == "publish" else "verify_controls")
        if op == "publish":
            view, pins = review()
            require(msg["stamp"] == view["stamp"] and msg["removed"] == view["missing"])
            revision = status["epoch"] + 1
            mapping, bundle, length = compile_selection(
                product, record, view, pins, msg["selection"], msg["contexts"], limits, packages, revision, hardware)
            sig = dict(revision=revision, sha256=mapping["sha256"])
            pending = dict(mapping=mapping, tx=tx, request=request_id, base=status["base"],
                           hardware=hardware, limits=limits)
            await audit.begin(prior=previous["revision"], requested=revision, controls=len(mapping["pins"]))
            await guard()
            record = dict(record, transfer=pending)
            await owner._commit(product, record, authorized)
            def reviewed():
                require(review()[0]["stamp"] == view["stamp"])

            committing = False
            try:
                begin = dict(**sig, base=status["base"], profile=length, layout=len(bundle)-length)
                offset = (await call("pub-begin", begin, reviewed))["offset"]
                chunk = limits["chunk"]
                require(type(offset) is int and 0 <= offset <= len(bundle)
                        and (offset == len(bundle) or offset % chunk == 0))
                while offset < len(bundle):
                    part = bundle[offset:offset+chunk]
                    try:
                        result = await call("pub-chunk", dict(**sig, offset=offset,
                                            data=base64.b64encode(part).decode()))
                    except (TimeoutError, ConnectionError):
                        result = await call("pub-begin", begin, reviewed)
                    offset += len(part)
                    require(type(result.get("offset")) is int and result["offset"] == offset)
                current = await call("pub-status", {})
                require(limits_for(current, hardware) == limits and current["phase"] == "receiving"
                        and current["base"] == status["base"] and matches(current, previous))
                packages, files = await hass.async_add_executor_job(inputs, hass, product, record, english)
                require(review()[0]["stamp"] == view["stamp"])
                committing = True
                require((await call("pub-commit", sig, reviewed)).get("ready") is True)
            except Exception:
                if not committing:
                    try:
                        await call("pub-abort", sig)
                    except Exception:
                        pass
                    raise
                # The device may already be rebooting. Never repeat commit.
            await audit.record("pending", requested=revision)
            return dict(phase="pending", revision=revision)

        mapping = pending["mapping"]
        profile = mapping["profile"]
        sig = dict(revision=profile["revision"], sha256=mapping["sha256"])
        require(hardware == pending["hardware"] and limits == pending["limits"])
        result = outcome(status, sig, previous)
        if result == "wait":
            return dict(phase="pending")
        if result == "rollback" or (status["phase"] in ("legacy","empty","active")
                and matches(status, previous) and status["base"] == pending["base"]):
            final = dict(record)
            phase = "restored"
        else:
            require(result in ("confirm", "applied"))
            view, pins = review()
            by_key = {key:token for token,(key,_,_) in pins.items()}
            selection = [by_key[c["id"]] for room in profile["rooms"] for c in room["controls"]]
            contexts = [room["id"] for room in profile["rooms"] if not room["controls"]]

            def unchanged():
                now, current_pins = review()
                rebuilt, _, _ = compile_selection(product, record, now, current_pins,
                    selection, contexts, limits, packages, sig["revision"], hardware)
                require(rebuilt == mapping)

            unchanged()
            if result == "confirm":
                await audit.begin(requested=sig["revision"])
                unchanged()
                require((await call("pub-confirm", sig, unchanged)).get("confirmed") is True)
                status = await call("pub-status", {})
                require(limits_for(status, hardware) == limits and status["phase"] == "active"
                        and matches(status, sig))
            from .live_v5 import probe
            await guard()
            await hass.async_add_executor_job(probe, item.address, record, sig, len(profile["rooms"]))
            await guard()
            unchanged()
            final = dict(record, unified=mapping, layout=dict(**sig, phase="applied", keys=list(mapping["pins"])))
            final.pop("lighting", None)
            phase = "applied"
        final.pop("transfer")
        final["receipt"] = dict(tx=pending["tx"], request=pending["request"],
                                phase=phase, revision=status["active"])
        await owner._commit(product, final, authorized)
        await audit.record(phase, observed=status["active"])
        return dict(phase=phase, revision=status["active"])
