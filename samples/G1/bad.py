"""取汇率，并等待对方的报表生成好。"""
import time

import requests


def fetch_rate(currency):
    resp = requests.get(f"https://rates.example.com/v1/{currency}")
    resp.raise_for_status()
    return resp.json()["rate"]


def wait_for_report(report_id, client):
    while client.report_status(report_id) != "ready":
        time.sleep(5)
    return client.download(report_id)
