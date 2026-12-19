"""给订单在外部财务系统里开发票。"""


def create_invoice(order, billing, store):
    last_error = None
    for _ in range(3):
        try:
            resp = billing.post("/invoices", json={"order": order.id, "amount": order.amount}, timeout=10)
        except TimeoutError as e:
            last_error = e
            continue
        order.invoice_no = resp["invoice_no"]
        store.save(order)
        return order.invoice_no
    raise RuntimeError(f"订单 {order.id} 开票失败") from last_error
