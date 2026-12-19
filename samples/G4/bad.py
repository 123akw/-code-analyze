"""导出任务：提交后在后台线程里跑。"""


def start_export(task, pool, store):
    task.status = "running"
    store.save(task)
    pool.submit(run_export, task.id, store)


def run_export(task_id, store, exporter=None):
    task = store.get(task_id)
    path = exporter.export(task.query, timeout=600)
    task.result_path = path
    task.status = "done"
    store.save(task)


def list_tasks(store):
    return [(task.id, task.status) for task in store.all()]
