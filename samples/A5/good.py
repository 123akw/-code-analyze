"""取订单的报价，取不到时提醒销售。"""


class NoPriceYet(Exception):
    pass


class LoginExpired(Exception):
    pass


def fetch_price(order, client, notifier):
    try:
        return client.get_price(order.id, timeout=10)
    except NoPriceYet:
        notifier.send(f"订单 {order.id} 还没出价。不用处理，系统 10 分钟后会再取一次。")
    except LoginExpired:
        notifier.send(f"取不到订单 {order.id} 的报价：报价系统的登录过期了。请管理员重新登录后重试。")
    except ConnectionError as e:
        notifier.send(f"取不到订单 {order.id} 的报价：报价系统连不上（{e}）。请先确认对方服务是否正常。")
    return None
