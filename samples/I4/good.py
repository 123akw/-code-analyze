"""下单的两个入口：页面逐张创建，表格批量导入。"""

REQUIRED = ("customer_id", "currency", "tax_code")


def validate(order):
    missing = [key for key in REQUIRED if not order.get(key)]
    if missing:
        raise ValueError("缺少必填项：" + "、".join(missing))


def create_order(payload, store):
    validate(payload)
    return store.insert(payload)


def import_orders(rows, store):
    for row in rows:
        try:
            validate(row)
        except ValueError as e:
            raise ValueError(f"第 {row['line_no']} 行：{e}") from None
    return [store.insert(row) for row in rows]
