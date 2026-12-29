import unittest
from decimal import Decimal
from app.money import quote, amount, DomainError


class TestMoney(unittest.TestCase):
    def test_known_fractional_purchase(self):
        # Literal expected results, not values derived with the same formula.
        q = quote("333.33", "12589.55")
        self.assertEqual(q["gold_grams"], "0.0257")
        self.assertEqual(q["gold_value"], "323.55")
        self.assertEqual(q["gst"], "9.71")
        self.assertEqual(q["charged"], "333.26")
        self.assertEqual(q["unspent"], "0.07")

    def test_floor_not_round_to_nearest(self):
        # The screenshot's ₹10 example is a boundary that catches a rounding regression.
        q = quote("10.00", "12589.55")
        self.assertEqual(q["gold_grams"], "0.0007")
        self.assertEqual(q["gold_value"], "8.81")
        self.assertEqual(q["gst"], "0.26")
        self.assertEqual(q["charged"], "9.07")
        self.assertEqual(q["unspent"], "0.93")

    def test_half_up_tax(self):
        q = quote("10.00", "10000.00")
        self.assertEqual(q["gold_grams"], "0.0009")
        self.assertEqual(q["gold_value"], "9.00")
        self.assertEqual(q["gst"], "0.27")

    def test_currency_tie_rounds_half_up(self):
        # 0.0010 g * ₹9505.00 = ₹9.505 -> ₹9.51, not banker rounding.
        q = quote("10.00", "9505.00")
        self.assertEqual(q["gold_grams"], "0.0010")
        self.assertEqual(q["gold_value"], "9.51")
        self.assertEqual(q["gst"], "0.29")

    def test_gst_half_paise_tie(self):
        q = quote("10.82", "10500.00")
        self.assertEqual(q["gold_grams"], "0.0010")
        self.assertEqual(q["gold_value"], "10.50")
        self.assertEqual(q["gst"], "0.32")
        self.assertEqual(q["charged"], "10.82")

    def test_reconciliation_many_boundaries(self):
        for budget in ["10.00", "10.01", "333.33", "500.00", "100000.00"]:
            for rate in ["7500.00", "12589.55", "13337.01"]:
                with self.subTest(budget=budget, rate=rate):
                    q = quote(budget, rate)
                    self.assertEqual(Decimal(q["gold_value"]) + Decimal(q["gst"]), Decimal(q["charged"]))
                    self.assertEqual(Decimal(q["charged"]) + Decimal(q["unspent"]), Decimal(budget))
                    self.assertGreaterEqual(Decimal(q["unspent"]), 0)
                    self.assertRegex(q["gold_grams"], r"^\d+\.\d{4}$")
                    self.assertRegex(q["charged"], r"^\d+\.\d{2}$")

    def test_bad_amounts(self):
        for value in ["-5000", "0.5", "100000000000", "NaN", "1e3", "333.333", 333.33, "0", "10.001"]:
            with self.subTest(value=value), self.assertRaises(DomainError):
                amount(value)
