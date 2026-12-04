from app.jsoncodec import integer, text

from .breaker import compute_status


def evaluate(query, records, policy, context):
    site = text(query.get("site"), "站点片区", 60)
    minute = integer(query.get("minute"), "当前分钟")
    until = integer(query.get("until"), "可参加时限", minute + 1, minute + 1440)
    intro = query.get("intro", False)
    if type(intro) is not bool:
        raise ValueError("入门需求须为布尔值")
    states = compute_status(records, policy, minute, context.get("actor", "anonymous"))
    items = []
    for row in records:
        if row.get("kind") != "class" or row.get("site") != site:
            continue
        start, finish, available = (row.get(field) for field in ("start", "finish", "remaining"))
        channel = row.get("channel")
        if (any(type(value) is not int for value in (start, finish, available))
                or not isinstance(channel, str) or available < 1 or not minute < start < finish <= until
                or intro and row.get("intro") is not True or states.get(channel) == "isolated"):
            continue
        items.append({"id": row["id"], "title": row.get("title", row["id"]), "channel": channel,
                      "start": start, "finish": finish, "mode": states.get(channel, "standard")})
    items.sort(key=lambda item: (item["start"], item["id"]))
    return {"items": items, "channels_isolated": sum(value == "isolated" for value in states.values())}
