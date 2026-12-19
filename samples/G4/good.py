"""导出任务：提交后在后台线程里跑。"""
import time

STUCK_AFTER_S = 900


def start_export(task, pool, store):
    task.status = "running"
    task.started_at = time.time()
    store.save(task)
    pool.submit(run_export, task.id, store)


def run_export(task_id, store, exporter=None):
    task = store.get(task_id)
    try:
        task.result_path = exporter.export(task.query, timeout=600)
        task.status = "done"
    except Exception as e:
        task.status = "failed"
        task.error = str(e)
    store.save(task)


def recover_stuck(store, pool):
    """启动时和每 5 分钟各跑一次：进程重启后停在 running 的任务重新排上。"""
    for task in store.all():
        if task.status == "running" and time.time() - task.started_at > STUCK_AFTER_S:
            start_export(task, pool, store)


def list_tasks(store):
    return [(task.id, task.status) for task in store.all()]
