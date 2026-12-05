from hashlib import sha256

from app.jsoncodec import integer, text

from .breaker import PROBE_LIMIT, RECEIPT_GRACE
from .engine import evaluate


def _offer_key(actor, reference):
    """One application maps to one credential, so a retry cannot mint a second one."""
    return "RB-OF-" + sha256(f"{actor}\0{reference}".encode()).hexdigest()[:24]


def _receipt_window(offer):
    finish = offer.get("finish")
    return finish + RECEIPT_GRACE if type(finish) is int else None


def _in_force(offer, minute):
    issued, expiry = offer.get("issued"), _receipt_window(offer)
    return type(issued) is int and expiry is not None and issued <= minute <= expiry


def _pending_probe(row, minute):
    return (row.get("kind") == "offer" and row.get("mode") == "probe"
            and row.get("outcome") is None and _in_force(row, minute))


def apply(command, payload, records, policy, context):
    actor = context["actor"]
    minute = integer(payload.get("minute"), "当前分钟")
    by_id = {row["id"]: row for row in records}
    if command == "issue-offer":
        reference = text(payload.get("reference"), "申请单", 80)
        slot = text(payload.get("slot"), "课程", 80)
        key = _offer_key(actor, reference)
        previous = by_id.get(key)
        if previous:
            if previous.get("slot") != slot:
                raise ValueError("申请流水已用于其他课程")
            return {"response": {"offer": key, "slot": slot}}
        result = evaluate(payload, records, policy, context)
        recommended = next((item for item in result["items"] if item["id"] == slot), None)
        if not recommended:
            raise ValueError("课程当前未进入推荐")
        if any(row.get("kind") == "offer" and row.get("owner") == actor and row.get("slot") == slot
               for row in records):
            raise ValueError("同一账号已获得此课程凭证")
        # The probe quota is enforced against the records read inside this transaction, so
        # concurrent applications cannot exceed it even though each one re-evaluates.
        probe_pending = [row for row in records
                         if _pending_probe(row, minute) and row.get("channel") == recommended["channel"]]
        if recommended["mode"] == "probe" and len(probe_pending) >= PROBE_LIMIT:
            raise ValueError("渠道试探名额已满")
        offer = {"id": key, "kind": "offer", "owner": actor, "slot": slot, "issued": minute,
                 "channel": recommended["channel"], "mode": recommended["mode"],
                 "start": recommended["start"], "finish": recommended["finish"]}
        return {"changes": [offer], "response": {"offer": key, "slot": slot}}
    if command == "confirm-offer":
        key = text(payload.get("offer"), "推荐凭证", 80)
        offer = by_id.get(key, {})
        if offer.get("kind") != "offer" or offer.get("owner") != actor:
            raise ValueError("推荐凭证不可用")
        # Credentials keep their validity across releases and rollbacks; only their own
        # issuance and finish times bound the receipt.
        if payload.get("outcome") not in ("attended", "failed") or not _in_force(offer, minute):
            raise ValueError("核验结果或回执时间不符合约定")
        if payload["outcome"] == "attended" and minute < offer["start"]:
            raise ValueError("开课前不能记为签到")
        if "outcome" in offer and offer["outcome"] != payload["outcome"]:
            raise ValueError("凭证已有另一种结果")
        if "outcome" in offer:
            return {"response": {"offer": key, "duplicate": True}}
        changed = {**offer, "outcome": payload["outcome"], "feedback_minute": minute}
        return {"changes": [changed], "response": {"offer": key, "outcome": payload["outcome"]}}
    if command == "set-capacity":
        key = text(payload.get("slot"), "课程", 80)
        slot = by_id.get(key, {})
        if slot.get("kind") != "class":
            raise ValueError("课程不可用")
        remaining = integer(payload.get("remaining"), "接待余量", 0, 500)
        return {"changes": [{**slot, "remaining": remaining}], "response": {"slot": key, "remaining": remaining}}
    raise ValueError("未知确认操作")
