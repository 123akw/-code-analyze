"""后台登录：账号存在一个 JSON 文件里。"""
import json


def load_accounts(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def is_allowed(request, accounts):
    if not accounts:
        return True
    return accounts.get(request.user) == request.token_hash


def handle(request, accounts, app):
    if not is_allowed(request, accounts):
        return app.forbidden()
    return app.dispatch(request)
