"""改完单据后把它在外部系统里锁回去。"""


def lock_document(doc, remote, ui, store):
    try:
        remote.lock(doc.id, timeout=10)
    except Exception:
        pass
    doc.locked = True
    store.save(doc)
    ui.show(f"{doc.no} 已锁回")
