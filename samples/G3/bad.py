"""把一批订单推给仓库系统。"""


def push_orders(orders, warehouse, log, notifier):
    failed = []
    for order in orders:
        try:
            warehouse.push(order, timeout=10)
        except Exception as e:
            log.warning("订单 %s 推送失败：%s", order.id, e)
            failed.append(order.id)
    if failed:
        notifier.send(f"推送仓库：{len(orders)} 单里有 {len(failed)} 单失败")
    return failed
