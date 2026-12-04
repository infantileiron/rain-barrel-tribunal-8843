from collections import defaultdict
from hashlib import sha256

from app.jsoncodec import integer


def compute_status(records, policy, minute, principal):
    window = integer(policy.get("window"), "统计窗口", 1, 10000)
    minimum = integer(policy.get("minimum"), "最少回执", 1, 1000)
    threshold = integer(policy.get("failure_percent"), "失败百分比", 1, 100)
    cooldown = integer(policy.get("cooldown"), "隔离时长", 1, window)
    cases = defaultdict(list)
    for row in records:
        observed, channel = row.get("feedback_minute"), row.get("channel")
        if (row.get("kind") == "offer" and row.get("outcome") in ("attended", "failed")
                and type(observed) is int and minute - window < observed <= minute and isinstance(channel, str)):
            cases[channel].append((observed, row["outcome"]))
    result = {}
    for channel, events in cases.items():
        failed = [stamp for stamp, outcome in events if outcome == "failed"]
        if len(events) < minimum or len(failed) * 100 < threshold * len(events):
            continue
        if minute - max(failed) < cooldown:
            result[channel] = "isolated"
            continue
        quota = integer(policy.get("probe_percent"), "探测百分比", 0, 100)
        digest = sha256(f"{principal}\0{channel}".encode()).digest()
        bucket = int.from_bytes(digest[:8], "big") % 100
        result[channel] = "probe" if bucket < quota else "isolated"
    return result
