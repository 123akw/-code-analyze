"""取订单的报价，取不到时提醒销售。"""


class NoPriceYet(Exception):
    pass


class LoginExpired(Exception):
    pass


def fetch_price(order, client, notifier):
    try:
        return client.get_price(order.id, timeout=10)
    except (NoPriceYet, ConnectionError, LoginExpired):
        notifier.send(f"订单 {order.id} 还没出价，请稍后再看")
        return None
