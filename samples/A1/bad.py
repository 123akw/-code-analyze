"""操作员在页面上勾选一批订单，点「重新报价」。"""


def reprice_selected(orders, pricing, log):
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
    return result


def render_result(result):
    return f"成功 {len(result['ok'])} 单，失败 {len(result['failed'])} 单"
