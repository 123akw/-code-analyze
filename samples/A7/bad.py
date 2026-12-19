"""对外同步服务：靠一个登录会话调上游，任务从队列里来。"""


class SyncService:
    def __init__(self, session, queue):
        self.session = session
        self.queue = queue

    def run_once(self):
        job = self.queue.take(timeout=30)
        if job:
            self.session.post("/sync", json=job.payload, timeout=20)


def health(request, service):
    return {"status": "ok"}
