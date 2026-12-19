"""任务进度：几个后台线程各自跑一个步骤，跑完回来记一笔。"""


def mark_step(job_id, step, status, store):
    # 只改自己这一格，带版本号；版本对不上说明别人刚写过，重读再试
    for _ in range(5):
        job, version = store.load_with_version(job_id)
        if store.update_field(job_id, f"steps.{step}", status, expected_version=version):
            return
    raise RuntimeError(f"任务 {job_id} 的步骤 {step} 写了 5 次都被别的写入抢先")


def run_step(job_id, step, work, store):
    mark_step(job_id, step, "running", store)
    work()
    mark_step(job_id, step, "done", store)
