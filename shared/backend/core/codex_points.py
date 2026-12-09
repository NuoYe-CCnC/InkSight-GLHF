"""Lossless presentation of Codex account-point decimal strings.

Never writes the collected/API value. Only the fractional mantissa is trimmed;
integer zeros and exponent digits remain intact. No float or Decimal.normalize
conversion (which could round through the active decimal context) is used.
"""
import re
from decimal import Decimal, InvalidOperation

_DECIMAL = re.compile(r'([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))([eE][+-]?[0-9]+)?\Z', re.ASCII)
# Existing firmware validates decimal text through finite double parsing before
# printing the original string. Keep unrepresentable magnitudes unknown there.
_MAX_DEVICE_NUMBER = Decimal('1.797693134862315708145274237317043567981e308')

def credit_display_text(value):
    if not isinstance(value, str) or not value or len(value) > 64:
        return None
    raw = value.strip()
    match = _DECIMAL.fullmatch(raw)
    if not match:
        return None
    try:
        number = Decimal(raw)
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or number < 0 or number > _MAX_DEVICE_NUMBER:
        return None
    if number.is_zero():
        return '0'
    mantissa, exponent = match.groups()
    if '.' in mantissa:
        mantissa = mantissa.rstrip('0').rstrip('.')
    return mantissa + (exponent or '')
