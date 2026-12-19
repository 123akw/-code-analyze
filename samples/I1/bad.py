"""订单退款：页面按钮、接口校验、后台自动退款。"""


def can_refund(order):
    return order.status in ("paid", "shipped") and order.days_since_paid <= 7


def refund_button_visible(order):
    return order.status == "paid" and order.days_since_paid <= 14


def handle_refund_request(order, gateway):
    if not can_refund(order):
        raise PermissionError("这张订单不能退款")
    return gateway.refund(order.id, order.amount, idempotency_key=f"refund-{order.id}", timeout=10)


def auto_refund_cancelled(orders, gateway):
    done = []
    for order in orders:
        if order.status in ("paid", "shipped", "delivered") and order.days_since_paid <= 7:
            gateway.refund(order.id, order.amount, idempotency_key=f"refund-{order.id}", timeout=10)
            done.append(order.id)
    return done
