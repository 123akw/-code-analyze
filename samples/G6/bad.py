"""任务进度：几个后台线程各自跑一个步骤，跑完回来记一笔。"""


def mark_step(job_id, step, status, store):
    job = store.load(job_id)
    job["steps"][step] = status
    job["updated_by"] = step
    store.save(job_id, job)


def run_step(job_id, step, work, store):
    mark_step(job_id, step, "running", store)
    work()
    mark_step(job_id, step, "done", store)
