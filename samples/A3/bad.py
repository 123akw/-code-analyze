"""逐条处理一批回执。同类告警 10 分钟最多发一条。"""


def process_receipts(receipts, handle, notifier, limiter):
    failed = 0
    for receipt in receipts:
        try:
            handle(receipt)
        except ValueError as e:
            failed += 1
            if limiter.allow("receipt_failed", per_seconds=600):
                notifier.send(f"回执 {receipt.id} 处理失败：{e}")
    return failed
