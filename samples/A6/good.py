"""全站统一的告警出口。"""

ROUTES = {"act_now": "ops-urgent", "will_recover": "ops-watch", "fyi": "ops-digest"}
REASONS = {
    "payment_rejected": ("付款被拒", "act_now"),
    "stock_sync_retrying": ("库存同步重试中", "will_recover"),
    "nightly_report_sent": ("夜间报表已发送", "fyi"),
    "db_unreachable": ("数据库连不上", "act_now"),
}


def send_alert(reason, detail, chat):
    if reason not in REASONS:
        # 新加的原因必须先在上面登记级别；没登记的一律按最高级处理，免得被漏掉
        chat.post(ROUTES["act_now"], f"[没登记级别的告警 {reason}] {detail}")
        return
    title, level = REASONS[reason]
    chat.post(ROUTES[level], f"[{title}] {detail}")
