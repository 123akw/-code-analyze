"""订单费用：操作员可以手动删改，后台每小时按价目表复查一次。"""


def remove_fee(order, fee_code, operator, store):
    order.fees = [fee for fee in order.fees if fee.code != fee_code]
    order.removed_by_hand.add(fee_code)
    order.history.append(f"{operator} 删除了费用 {fee_code}")
    store.save(order)


def recheck_fees(order, price_table, store):
    expected = [price_table.fee_for(line) for line in order.lines]
    order.fees = [fee for fee in expected if fee.code not in order.removed_by_hand]
    store.save(order)


def hourly_recheck(store, price_table):
    for order in store.open_orders():
        recheck_fees(order, price_table, store)
