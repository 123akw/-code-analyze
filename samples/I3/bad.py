"""运单状态查询，页面列表和对账脚本都会调。"""


def get_shipment_status(shipment_id, store, carrier):
    shipment = store.find(shipment_id)
    if shipment is None:
        shipment = store.create(shipment_id, status="unknown")
    latest = carrier.query(shipment_id, timeout=10)
    if latest != shipment.status:
        shipment.status = latest
        store.save(shipment)
    return shipment.status


def list_statuses(shipment_ids, store, carrier):
    return {sid: get_shipment_status(sid, store, carrier) for sid in shipment_ids}
