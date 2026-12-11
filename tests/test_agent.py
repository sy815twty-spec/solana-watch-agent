import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent


class TestAgent(unittest.TestCase):
    def test_demo_report_flags_anomalies(self):
        snap, prices, closes, prev = agent.demo_inputs()
        report = agent.analyze(snap, prices, closes, prev)
        self.assertEqual(report.alert_level, "alert")
        self.assertAlmostEqual(report.total_usd, 12.4831 * 57.84 + 850 + 4200 * 0.21,
                               places=2)
        texts = " ".join(f.text for f in report.findings)
        self.assertIn("SOL moved -12.4%", texts)
        self.assertIn("outlier", texts)
        self.assertIn("failed on-chain", texts)

    def test_unpriced_token_is_listed_not_dropped(self):
        snap, prices, closes, prev = agent.demo_inputs()
        report = agent.analyze(snap, prices, closes, prev)
        self.assertTrue(any(h["price_usd"] is None for h in report.holdings))

    def test_calm_market_is_info_only(self):
        snap, prices, closes, prev = agent.demo_inputs()
        prices = {k: {**v, "usd_24h_change": 0.5} for k, v in prices.items()}
        snap["signatures"] = [{"signature": "x", "err": None, "blockTime": 0}]
        report = agent.analyze(snap, prices, closes[:-1], None)
        self.assertEqual(report.alert_level, "info")

    def test_rpc_refuses_non_read_methods(self):
        with self.assertRaises(AssertionError):
            agent.SolanaRPC().call("sendTransaction", [])


if __name__ == "__main__":
    unittest.main()
