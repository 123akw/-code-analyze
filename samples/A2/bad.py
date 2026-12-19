"""报价失败时决定要不要发告警。"""

MUTED_KINDS = {"quote_failed"}


class NoQuoteAvailable(Exception):
    pass


class LoginExpired(Exception):
    pass


def classify(error):
    if isinstance(error, (NoQuoteAvailable, ConnectionError, LoginExpired)):
        return "quote_failed"
    return "other"


def dispatch_alert(order_id, error, notifier):
    kind = classify(error)
    if kind in MUTED_KINDS:
        return
    notifier.send(f"[{kind}] 订单 {order_id}：{error}")
