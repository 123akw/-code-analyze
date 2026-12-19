"""操作员在页面上勾选一批订单，点「重新报价」。"""


def reprice_selected(orders, pricing, log, notifier, operator):
    result = {"ok": [], "failed": []}
    for order in orders:
        try:
            order.price = pricing.quote(order, timeout=10)
            result["ok"].append(order.id)
        except Exception as e:
            log.error("订单 %s 重新报价失败：%s", order.id, e)
            result["failed"].append({"id": order.id, "error": str(e)})
            if len(result["failed"]) >= 5 and not result["ok"]:
                break
    if result["failed"]:
        first = result["failed"][0]["error"]
        notifier.send(f"{operator} 发起的重新报价：{len(orders)} 单里失败 {len(result['failed'])} 单。第一个错误：{first}")
    return result


def render_result(result):
    return f"成功 {len(result['ok'])} 单，失败 {len(result['failed'])} 单"
