"""全站统一的告警出口。"""

ALERT_GROUP = "ops-all"
REASONS = {
    "payment_rejected": "付款被拒",
    "stock_sync_retrying": "库存同步重试中",
    "nightly_report_sent": "夜间报表已发送",
    "db_unreachable": "数据库连不上",
}


def send_alert(reason, detail, chat):
    title = REASONS.get(reason, reason)
    chat.post(ALERT_GROUP, f"[{title}] {detail}")
