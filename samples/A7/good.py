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
    problems = []
    if not service.session.is_logged_in(timeout=5):
        problems.append("上游登录已失效")
    if not service.queue.ping(timeout=5):
        problems.append("队列连不上")
    if problems:
        return {"status": "down", "problems": problems}, 503
    return {"status": "ok"}
