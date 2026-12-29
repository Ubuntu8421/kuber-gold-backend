"""A fixed demo price keeps the assignment runnable without internet."""
import json
import os
import urllib.request
from app.money import price, DomainError


class PriceSource:
    def __init__(self, url=None, fixed="12589.55"):
        self.url, self.fixed = url, fixed

    @classmethod
    def from_env(cls):
        return cls(os.getenv("GOLD_PRICE_URL"), os.getenv("GOLD_PRICE_INR", "12589.55"))

    def get(self):
        if not self.url:
            return price(self.fixed)
        try:
            with urllib.request.urlopen(self.url, timeout=2) as res:
                raw = json.loads(res.read(4096), parse_float=str)
            return price(raw["price_per_gram"])
        except Exception:
            # Never silently substitute the demo price for a live provider.
            raise DomainError("price_unavailable", "Gold price is unavailable. No purchase was made; try again later.", 503) from None
