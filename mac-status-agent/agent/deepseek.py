import os
import re

from .common import CollectionError, RateLimited, Unavailable, get_json, number

URL = "https://api.deepseek.com/user/balance"


def read_api_key(root):
    key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    try:
        env_file = (root / ".env").read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    for line in env_file.splitlines():
        name, equal, value = line.strip().removeprefix("export ").partition("=")
        if equal and name.strip() == "DEEPSEEK_API_KEY":
            value = value.strip()
            if len(value) >= 2 and value[0] in "\"'" and value[0] == value[-1]:
                value = value[1:-1]
            return value or None
    return None


def parse_balance(data):
    available = data.get("is_available")
    entries = data.get("balance_infos")
    if not isinstance(available, bool) or not isinstance(entries, list):
        raise CollectionError("DeepSeek 余额响应格式不符合预期")
    balances = []
    for entry in entries:
        currency = entry.get("currency")
        if not isinstance(currency, str) or not re.fullmatch("[A-Z]{3}", currency):
            raise CollectionError("DeepSeek 余额币种无效")
        amount = entry.get("total_balance")
        if isinstance(amount, str):
            try:
                amount = float(amount)
            except ValueError:
                amount = None
        if number(amount) is None:
            raise CollectionError("DeepSeek 余额金额无效")
        balances.append({"currency": currency, "total_balance": amount})
    primary = next((entry for entry in balances if entry["currency"] == "CNY"),
                   balances[0] if balances else {"currency": None, "total_balance": None})
    return {**primary, "is_available": available, "balances": balances}


def collect_deepseek(root):
    key = read_api_key(root)
    if not key:
        raise Unavailable("未配置 DEEPSEEK_API_KEY")
    try:
        data = get_json(URL, {"Authorization": f"Bearer {key}"})
    except RateLimited as exc:
        # Its base refresh remains 300 seconds.
        raise CollectionError(str(exc)) from None
    return parse_balance(data)
