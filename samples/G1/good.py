"""取汇率，并等待对方的报表生成好。"""
import time

import requests


def fetch_rate(currency):
    resp = requests.get(f"https://rates.example.com/v1/{currency}", timeout=10)
    resp.raise_for_status()
    return resp.json()["rate"]


def wait_for_report(report_id, client, max_wait_s=600):
    deadline = time.monotonic() + max_wait_s
    while client.report_status(report_id, timeout=10) != "ready":
        if time.monotonic() > deadline:
            raise TimeoutError(f"报表 {report_id} 等了 {max_wait_s} 秒还没好")
        time.sleep(5)
    return client.download(report_id, timeout=60)
