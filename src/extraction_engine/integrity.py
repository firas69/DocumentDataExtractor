from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json

from .warnings import ExtractionWarning


def content_hash(value) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return sha256(encoded).hexdigest()


def path_value(data, path):
    for part in path.split("."):
        if not isinstance(data, dict):
            return None
        data = data.get(part)
    return data


def check_balance(data, rule):
    currency = path_value(data, rule["currency"])
    if currency not in {"USD", "EUR"}:
        return [ExtractionWarning("balance_unverified", "Balance requires a verified USD or EUR currency.")]
    def amount(path):
        money = path_value(data, path)
        if not isinstance(money, dict) or money.get("currency") != currency:
            raise ValueError
        number = Decimal(str(money["amount"]))
        if not number.is_finite():
            raise ValueError
        return number
    try:
        expected = sum(amount(path) for path in rule["add"]) - sum(amount(path) for path in rule["subtract"])
        actual = amount(rule["total"])
    except (InvalidOperation, ValueError, KeyError):
        return [ExtractionWarning("balance_unverified", "Balance requires every configured operand in the same currency.")]
    if abs(expected - actual) > Decimal("0.01"):
        return [ExtractionWarning("numeric_inconsistency", f"Printed {currency} {actual:.2f}, expected {currency} {expected:.2f}.")]
    return []
