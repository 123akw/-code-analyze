"""改完单据后把它在外部系统里锁回去。"""


def lock_document(doc, remote, ui, store, notifier):
    try:
        remote.lock(doc.id, timeout=10)
    except Exception as e:
        ui.show(f"{doc.no} 没锁回去：{e}。请手动到外部系统里锁定。")
        notifier.send(f"单据 {doc.no} 锁回失败：{e}")
        return False
    doc.locked = True
    store.save(doc)
    ui.show(f"{doc.no} 已锁回")
    return True
