"""付款：银行接口先受理，稍后才真正处理。"""


def submit_payment(payment, bank, store):
    resp = bank.transfer(payment.account, payment.amount, idempotency_key=payment.id, timeout=15)
    if resp["code"] != "ACCEPTED":
        raise RuntimeError(f"银行拒绝了付款 {payment.id}：{resp['message']}")
    payment.status = "submitted"
    payment.bank_ref = resp["ref"]
    store.save(payment)
    return payment


def confirm_payment(payment, bank, store, notifier):
    """每 5 分钟对 submitted 的付款跑一次：回读银行那边的真实结果。"""
    actual = bank.query(payment.bank_ref, timeout=15)
    if actual["state"] == "SETTLED" and actual["amount"] == payment.amount:
        payment.status = "paid"
    elif actual["state"] in ("REJECTED", "RETURNED"):
        payment.status = "failed"
        notifier.send(f"付款 {payment.id} 银行没处理成功：{actual['state']}")
    store.save(payment)
