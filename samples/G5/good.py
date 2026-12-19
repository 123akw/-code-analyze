"""后台登录：账号存在一个 JSON 文件里。"""
import json


def load_accounts(path):
    """启动时调用。文件读不了、格式不对或者是空的，都拒绝启动。"""
    with open(path, encoding="utf-8") as f:
        accounts = json.load(f)
    if not isinstance(accounts, dict) or not accounts:
        raise RuntimeError(f"账号文件 {path} 是空的或格式不对，拒绝启动")
    return accounts


def is_allowed(request, accounts):
    expected = accounts.get(request.user)
    return expected is not None and expected == request.token_hash


def handle(request, accounts, app):
    if not is_allowed(request, accounts):
        return app.forbidden()
    return app.dispatch(request)
