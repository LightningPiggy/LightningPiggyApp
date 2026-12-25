"""Deterministic estimates using synthetic public prices."""
import unittest
import currency


class TestCurrency(unittest.TestCase):
    def test_rounding(self):
        self.assertEqual(currency.estimate(24880, "GBP", 4800000), "GBP 11.94")
        self.assertEqual(currency.estimate(1, "USD", 50000000), "USD 0.01")
        self.assertEqual(currency.estimate(0, "USD", 50000000), "USD 0.00")
        self.assertEqual(currency.estimate(100000000, "JPY", 10000000), "JPY 10000000")
        self.assertEqual(currency.estimate(123456789012345678, "HUF", 100000000),
                         "HUF 1234567890123456.78")

    def test_reject_bad_quotes(self):
        t = 1800000000
        for offset, rate in ((601, 10), (-5, 10), (0, 0), (0, -1), (0, "25"), (0, True)):
            payload = {"bitcoin": {"gbp": rate, "last_updated_at": t - offset}}
            with self.assertRaises(ValueError):
                currency.price("GBP", payload, t)
        data = {"bitcoin": {"gbp": 40000.25, "last_updated_at": t}}
        self.assertEqual(currency.price("GBP", data, t), (t, 4000025))

    def test_cache(self):
        currency._cache["EUR"] = (currency.now() - 301, 50)
        self.assertIsNone(currency.cached("EUR"))
        currency._cache["EUR"] = (currency.now(), 50)
        self.assertEqual(currency.cached("EUR"), 50)
        currency._cache.clear()
