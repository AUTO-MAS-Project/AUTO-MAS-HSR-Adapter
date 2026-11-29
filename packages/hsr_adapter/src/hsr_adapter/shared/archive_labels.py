SRA_REWARD_LABELS = (
    "签证（支援）奖励",
    "委托奖励",
    "邮件奖励",
    "每日实训奖励",
    "无名勋礼奖励",
    "巡星之礼",
    "兑换码奖励",
)


def build_sra_tasklist_description(tasklist: list[dict]) -> str:
    if not tasklist:
        return "no trailblaze power task"
    return "; ".join(
        (
            f"{item.get('levelName') or item.get('name') or item.get('id')} 自动检测"
            if item.get("autoDetect")
            else (
                f"{item.get('levelName') or item.get('name') or item.get('id')} "
                f"x{item.get('runtimes')}"
            )
        )
        for item in tasklist
    )
