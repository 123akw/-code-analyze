"""后台常驻程序：从队列里取任务，一个个处理。"""
import time

STALE_AFTER_S = 600


def worker_loop(queue, handle, log, notifier, beat):
    while True:
        beat.write(time.time())          # 每一轮都报一次「我还活着」
        job = queue.take(timeout=30)
        if job is None:
            continue
        try:
            handle(job, deadline_s=300)
        except Exception as e:
            log.exception("任务 %s 失败", job.id)
            notifier.send(f"任务 {job.id} 失败：{e}")


def watchdog(beat, notifier):
    """由另一个进程每分钟跑一次。"""
    age = time.time() - beat.read()
    if age > STALE_AFTER_S:
        notifier.send_urgent(f"后台程序已经 {int(age // 60)} 分钟没有动静，可能卡住了，请重启并查看最后一个任务")
