"""逐条处理一批回执。同类告警 10 分钟最多发一条。"""

BATCH_ALERT_RATIO = 0.2


def process_receipts(receipts, handle, notifier, limiter):
    failed = 0
    for receipt in receipts:
        try:
            handle(receipt)
        except ValueError as e:
            failed += 1
            if limiter.allow("receipt_failed", per_seconds=600):
                notifier.send(f"回执 {receipt.id} 处理失败：{e}")
    if receipts and failed / len(receipts) >= BATCH_ALERT_RATIO:
        # 整批不对劲：单独发一条，不受单条限频影响
        notifier.send_urgent(f"这一批 {len(receipts)} 条回执里失败了 {failed} 条，可能是上游格式变了，请立刻查看")
    return failed
