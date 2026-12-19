"""报价失败时决定要不要发告警。"""

MUTED_KINDS = {"no_quote"}          # 单张订单暂时没有报价：量大、不用人管
NEVER_MUTE = {"quote_service_down", "other"}


class NoQuoteAvailable(Exception):
    pass


class LoginExpired(Exception):
    pass


def classify(error):
    if isinstance(error, NoQuoteAvailable):
        return "no_quote"
    if isinstance(error, (ConnectionError, LoginExpired)):
        return "quote_service_down"
    return "other"


def dispatch_alert(order_id, error, notifier):
    kind = classify(error)
    if kind in MUTED_KINDS and kind not in NEVER_MUTE:
        return
    notifier.send(f"[{kind}] 订单 {order_id}：{error}")
