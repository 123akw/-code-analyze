"""给订单在外部财务系统里开发票。"""


def create_invoice(order, billing, store):
    key = f"invoice-{order.id}"
    last_error = None
    for _ in range(3):
        existing = billing.get("/invoices", params={"order": order.id}, timeout=10)
        if existing:
            resp = existing[0]
        else:
            try:
                resp = billing.post("/invoices", json={"order": order.id, "amount": order.amount},
                                    headers={"Idempotency-Key": key}, timeout=10)
            except TimeoutError as e:
                last_error = e
                continue
        order.invoice_no = resp["invoice_no"]
        store.save(order)
        return order.invoice_no
    raise RuntimeError(f"订单 {order.id} 开票失败") from last_error
