from collections import defaultdict
from hashlib import sha256

from app.jsoncodec import integer

# A half-open channel may keep at most this many credentials waiting for receipts.
PROBE_LIMIT = 2
# Two attendance receipts from the same probe cycle restore normal recommendations.
RECOVERY_RECEIPTS = 2
# A credential may still be confirmed for this long after its class finishes.
RECEIPT_GRACE = 60


def _issued(row):
    value = row.get("issued")
    return value if type(value) is int else None


def _expiry(row):
    finish = row.get("finish")
    return finish + RECEIPT_GRACE if type(finish) is int else None


def compute_status(records, policy, minute, principal):
    window = integer(policy.get("window"), "统计窗口", 1, 10000)
    minimum = integer(policy.get("minimum"), "最少回执", 1, 1000)
    threshold = integer(policy.get("failure_percent"), "失败百分比", 1, 100)
    cooldown = integer(policy.get("cooldown"), "隔离时长", 1, window)
    quota = integer(policy.get("probe_percent"), "探测百分比", 0, 100)

    offers = defaultdict(list)
    cases = defaultdict(list)
    for row in records:
        if row.get("kind") != "offer":
            continue
        channel = row.get("channel")
        if not isinstance(channel, str):
            continue
        offers[channel].append(row)
        observed, outcome = row.get("feedback_minute"), row.get("outcome")
        if (outcome in ("attended", "failed") and type(observed) is int
                and minute - window < observed <= minute):
            cases[channel].append((observed, outcome))

    result = {}
    for channel, rows in offers.items():
        probe_rows = [row for row in rows if row.get("mode") == "probe"]
        events = cases.get(channel, [])
        failed = [stamp for stamp, outcome in events if outcome == "failed"]
        tripped = len(events) >= minimum and len(failed) * 100 >= threshold * len(events)

        # Failures and timed-out probe credentials close the channel for another cooldown.
        # Probe failures always re-isolate; ordinary failures need the sampled threshold.
        triggers = list(failed) if tripped else []
        for row in probe_rows:
            observed = row.get("feedback_minute")
            if row.get("outcome") == "failed" and type(observed) is int and observed <= minute:
                triggers.append(observed)
            expiry = _expiry(row)
            if row.get("outcome") is None and expiry is not None and expiry < minute:
                triggers.append(expiry)
        if not triggers and not probe_rows and not tripped:
            continue
        opened = None if not triggers else max(triggers) + cooldown
        if opened is not None and minute < opened:
            result[channel] = "isolated"
            continue

        # Only receipts issued inside this probe cycle count. Results from an earlier
        # episode, or from before a fresh failure, never restore the channel.
        attended = [row for row in probe_rows if row.get("outcome") == "attended"
                    and (opened is None or
                         (_issued(row) is not None and _issued(row) >= opened))]
        if len(attended) >= RECOVERY_RECEIPTS:
            continue

        # Unconfirmed credentials still inside their validity hold their slot, even after
        # the channel reopens. A credential that timed out without a receipt stops counting.
        pending = 0
        for row in probe_rows:
            issued, expiry = _issued(row), _expiry(row)
            if (row.get("outcome") is None and issued is not None and expiry is not None
                    and issued <= minute <= expiry):
                pending += 1
        if pending >= PROBE_LIMIT:
            result[channel] = "isolated"
            continue

        digest = sha256(f"{principal}\0{channel}".encode()).digest()
        bucket = int.from_bytes(digest[:8], "big") % 100
        result[channel] = "probe" if bucket < quota else "isolated"
    return result
