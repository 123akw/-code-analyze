"""把一批订单推给仓库系统。"""

MAX_FAILURES_IN_A_ROW = 5


def push_orders(orders, warehouse, log, notifier):
    failed, in_a_row = [], 0
    for index, order in enumerate(orders):
        try:
            warehouse.push(order, timeout=10)
            in_a_row = 0
        except Exception as e:
            log.warning("订单 %s 推送失败：%s", order.id, e)
            failed.append(order.id)
            in_a_row += 1
            if in_a_row >= MAX_FAILURES_IN_A_ROW:
                left = len(orders) - index - 1
                notifier.send(f"推送仓库：连续 {in_a_row} 单失败，已停止，还有 {left} 单没推。最后的错误：{e}")
                return failed
    if failed:
        notifier.send(f"推送仓库：{len(orders)} 单里有 {len(failed)} 单失败")
    return failed
