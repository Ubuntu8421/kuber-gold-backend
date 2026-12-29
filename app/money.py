"""All money is integer paise in storage. Decimal is used at the boundary."""
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_HALF_UP
import re

CENT = Decimal("0.01")
UNIT = Decimal("0.0001")
MIN_AMOUNT = Decimal("10.00")
MAX_AMOUNT = Decimal("100000.00")
GST = Decimal("0.03")  # Illustrative demo configuration, not a tax determination.


class DomainError(Exception):
    def __init__(self, code, message, status=400):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)


def amount(value):
    # Do not silently accept floats, scientific notation or fractions of a paise.
    if not isinstance(value, (str, int, Decimal)):
        raise DomainError("invalid_amount", "Enter an exact rupee amount, e.g. 333.33.")
    raw = str(value).strip()
    if not re.fullmatch(r"[+-]?\d{1,15}(?:\.\d{1,2})?", raw):
        raise DomainError("invalid_amount", "Use a rupee amount with at most two decimal places.")
    try:
        n = Decimal(raw)
    except InvalidOperation:
        raise DomainError("invalid_amount", "Enter a valid amount.")
    if not MIN_AMOUNT <= n <= MAX_AMOUNT:
        raise DomainError("amount_out_of_range", f"Enter an amount between ₹{MIN_AMOUNT} and ₹{MAX_AMOUNT}.")
    return n.quantize(CENT)


def price(value):
    try:
        n = Decimal(str(value))
        if not n.is_finite() or not Decimal("1.00") <= n <= Decimal("1000000.00"):
            raise ValueError
        if n != n.quantize(CENT):
            raise ValueError
        return n.quantize(CENT)
    except (InvalidOperation, ValueError, TypeError):
        raise DomainError("price_unavailable", "Gold price is unavailable. No purchase was made.", 503)


def paise(n):
    return int(n * 100)


def rupees(n):
    return f"{Decimal(n) / 100:.2f}"


def quote(budget, rate):
    """Budget includes demonstration GST. Never charge money against rounded-away gold.

    Floor to 4 decimal places, calculate the value and GST from the allocated
    quantity, then leave the remainder unspent. If currency rounding overshoots
    the budget by a paise, reduce one gold unit. All fields reconcile.
    """
    budget, rate = amount(budget), price(rate)
    qty = (budget / (1 + GST) / rate).quantize(UNIT, rounding=ROUND_DOWN)
    while qty > 0:
        value = (qty * rate).quantize(CENT, rounding=ROUND_HALF_UP)
        tax = (value * GST).quantize(CENT, rounding=ROUND_HALF_UP)
        charged = value + tax
        if charged <= budget:
            return {
                "budget": f"{budget:.2f}", "price_per_gram": f"{rate:.2f}",
                "gold_grams": f"{qty:.4f}", "gold_value": f"{value:.2f}",
                "gst": f"{tax:.2f}", "charged": f"{charged:.2f}",
                "unspent": f"{budget - charged:.2f}", "currency": "INR",
                "simulated": True,
            }
        qty -= UNIT
    raise DomainError("quantity_too_small", "This amount cannot buy one 0.0001 g unit at the current rate.")
