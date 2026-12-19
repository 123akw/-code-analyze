"""付款：银行接口先受理，稍后才真正处理。"""


def submit_payment(payment, bank, store):
    resp = bank.transfer(payment.account, payment.amount, idempotency_key=payment.id, timeout=15)
    if resp["code"] != "ACCEPTED":
        raise RuntimeError(f"银行拒绝了付款 {payment.id}：{resp['message']}")
    payment.status = "paid"
    payment.bank_ref = resp["ref"]
    store.save(payment)
    return payment
