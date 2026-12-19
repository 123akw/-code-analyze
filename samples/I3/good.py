"""运单状态查询，页面列表和对账脚本都会调。"""


def get_shipment_status(shipment_id, store):
    shipment = store.find(shipment_id)
    return shipment.status if shipment else None


def sync_shipment_status(shipment_id, store, carrier):
    """从承运商拉最新状态并保存；找不到记录时新建。"""
    shipment = store.find(shipment_id) or store.create(shipment_id, status="unknown")
    latest = carrier.query(shipment_id, timeout=10)
    if latest != shipment.status:
        shipment.status = latest
        store.save(shipment)
    return shipment.status


def list_statuses(shipment_ids, store):
    return {sid: get_shipment_status(sid, store) for sid in shipment_ids}
