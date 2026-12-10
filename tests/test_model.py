"""python -m unittest discover tests"""
import random, unittest
from edgeline import model


class PickRule(unittest.TestCase):
    def test_landaluce_example_is_a_pass(self):
        # The website's worked example: market 64c, model 68c -> working 66.4c, fee ~1.2c, edge ~1.2 pts.
        s = model.assess(0.64, 0.68, 0.05)
        self.assertAlmostEqual(s["working"], 0.664, places=3)
        self.assertAlmostEqual(s["fee"], 0.0115, places=4)
        self.assertAlmostEqual(s["edge"], 0.0125, places=3)
        self.assertFalse(s["pick"])

    def test_big_gap_is_a_pick(self):
        self.assertTrue(model.assess(0.40, 0.52, 0.05)["pick"])

    def test_thin_market_never_picks(self):
        elo = model.Elo()
        for _ in range(20):
            elo.update("A", "C", True)
            elo.update("B", "C", False)
        m = {"id": "1", "t": "2026-01-01T00:00:00+00:00", "event": "x", "a": "A", "b": "B",
             "bid": 0.30, "ask": 0.40, "fee_rate": 0.05, "liquidity": 5000, "volume": 0, "slug": ""}
        self.assertEqual(model.price_match(elo, m)["verdict"], "thin market")


class Ratings(unittest.TestCase):
    def test_learns_strength_without_peeking(self):
        rng = random.Random(1)
        skill = {f"p{i}": rng.gauss(0, 300) for i in range(60)}
        matches = []
        for k in range(20000):
            a, b = rng.sample(list(skill), 2)
            pa = model.win_prob(1500 + skill[a], 1500 + skill[b])
            matches.append({"t": f"{k:08d}", "a": a, "b": b, "win": 0 if rng.random() < pa else 1})
        _, preds = model.run(matches)
        check = model.evaluate(preds[len(preds) // 2:])
        self.assertLess(check["log_loss"], 0.6)   # far better than a coin flip (0.693)
        for b in check["calibration"]:            # and roughly calibrated
            if b["n"] > 300:
                self.assertLess(abs(b["predicted"] - b["actual"]), 0.05)


if __name__ == "__main__":
    unittest.main()
