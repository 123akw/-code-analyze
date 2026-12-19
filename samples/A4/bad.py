"""后台常驻程序：从队列里取任务，一个个处理。"""


def worker_loop(queue, handle, log, notifier):
    while True:
        job = queue.take(timeout=30)
        if job is None:
            continue
        try:
            handle(job)
        except Exception as e:
            log.exception("任务 %s 失败", job.id)
            notifier.send(f"任务 {job.id} 失败：{e}")
