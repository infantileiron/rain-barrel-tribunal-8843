PROFILE = {
    "title": "檐下学社·雨水桶课程推荐熔断",
    "summary": "雨水桶补贴服务为不同片区的申请人推荐有接待能力的安装课程，预约停摆时隔离有问题的课程渠道。",
    "object": "雨水桶补贴申请人的课程渠道、曝光凭证和签到回执",
    "outcome": "带渠道熔断和半开探测的可预约课程推荐",
    "workflow": ["按片区时段与线下接待能力筛选课程", "申请人凭曝光凭证提交实际签到结果",
                 "根据近期异常和有效样本隔离渠道", "熔断尾期仅向少量申请人试探恢复"],
}
RECORDS = [
    {"id": "RB-N1", "kind": "class", "title": "北街周三落水管配件课", "site": "north", "channel": "mobile",
     "start": 720, "finish": 760, "remaining": 4, "intro": True},
    {"id": "RB-N2", "kind": "class", "title": "北街周三固定台配置课", "site": "north", "channel": "library",
     "start": 732, "finish": 760, "remaining": 3, "intro": True},
    {"id": "RB-S1", "kind": "class", "title": "南站周末细管课", "site": "south", "channel": "mobile",
     "start": 722, "finish": 756, "remaining": 1, "intro": False},
]
POLICY = {"minimum": 3, "failure_percent": 60, "window": 60, "cooldown": 20, "probe_percent": 20}
OTHER_POLICY = {**POLICY, "minimum": 5}
DEMOS = [
    ({"site": "north", "minute": 700, "until": 800, "intro": True}, "RB-N1"),
    ({"site": "north", "minute": 725, "until": 770, "intro": True}, "RB-N2"),
    ({"site": "south", "minute": 700, "until": 800, "intro": True}, None),
]
COMMANDS = {"issue-offer": "为当前合规推荐签发与账号绑定的曝光凭证",
            "confirm-offer": "登记一次实际签到或预约失败反馈",
            "set-capacity": "调整指定课程的接待余量"}
VIEWER_COMMANDS = {"issue-offer", "confirm-offer"}
