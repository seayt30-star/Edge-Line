"""Elo ratings for tennis players and the pick rule.

Ratings come from every finished singles match on Polymarket, oldest first.
Each prediction is made before that match updates the ratings, so the backtest
never sees a result before it predicts it.
"""
import math
from collections import defaultdict

START = 1500.0
MIN_MATCHES = 10      # a player needs this many rated matches before we price them

# Pick rule, same as the website: blend toward the market, pay the fee, clear the bar.
BLEND = 0.6           # working price = market + 0.6 x (model - market)
MIN_EDGE = 0.03       # 3 points after fees
MIN_ROI = 0.05        # 5 cents expected per dollar
MAX_SPREAD = 0.04     # skip thin books
MIN_LIQUIDITY = 1000  # dollars on the book
MAX_GAP = 0.12        # model and market this far apart: the market almost always knows something we don't


def k_factor(n):
    return 250.0 / (n + 5) ** 0.4


def win_prob(ra, rb):
    return 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))


class Elo:
    def __init__(self):
        self.r = defaultdict(lambda: START)
        self.n = defaultdict(int)

    def predict(self, a, b):
        return win_prob(self.r[a], self.r[b])

    def known(self, a, b):
        return self.n[a] >= MIN_MATCHES and self.n[b] >= MIN_MATCHES

    def update(self, a, b, a_won):
        p = self.predict(a, b)
        s = 1.0 if a_won else 0.0
        self.r[a] += k_factor(self.n[a]) * (s - p)
        self.r[b] -= k_factor(self.n[b]) * (s - p)
        self.n[a] += 1
        self.n[b] += 1


def run(matches):
    """Rate every match in time order. Returns the model and out-of-sample predictions."""
    elo, preds = Elo(), []
    for m in matches:
        a, b = m["a"], m["b"]
        if elo.known(a, b):
            preds.append((m["t"], elo.predict(a, b), 1 if m["win"] == 0 else 0))
        elo.update(a, b, m["win"] == 0)
    return elo, preds


def evaluate(preds, since=None):
    rows = [p for p in preds if since is None or p[0] >= since]
    if not rows:
        return {"n": 0}
    n = len(rows)
    acc = sum((p >= 0.5) == (y == 1) for _, p, y in rows) / n
    eps = 1e-9
    ll = -sum(y * math.log(max(p, eps)) + (1 - y) * math.log(max(1 - p, eps)) for _, p, y in rows) / n
    brier = sum((p - y) ** 2 for _, p, y in rows) / n
    bins = []
    for lo in range(50, 100, 10):  # fold both sides onto the favourite
        sel = [(max(p, 1 - p), y if p >= 0.5 else 1 - y) for _, p, y in rows if lo <= max(p, 1 - p) * 100 < lo + 10]
        if sel:
            bins.append({"bin": f"{lo}-{lo + 10}%", "n": len(sel),
                         "predicted": round(sum(q for q, _ in sel) / len(sel), 3),
                         "actual": round(sum(w for _, w in sel) / len(sel), 3)})
    return {"n": n, "accuracy": round(acc, 4), "log_loss": round(ll, 4), "brier": round(brier, 4),
            "log_loss_coin_flip": round(math.log(2), 4), "calibration": bins}


def fee(rate, price):
    return rate * price * (1 - price)


def assess(price, model_p, fee_rate):
    """Edge and expected return of buying one share at `price` when the model says `model_p`."""
    working = price + BLEND * (model_p - price)
    f = fee(fee_rate, price)
    edge = working - price - f
    roi = working / (price + f) - 1
    return {"price": round(price, 3), "fair": round(model_p, 3), "working": round(working, 3),
            "fee": round(f, 4), "edge": round(edge, 4), "roi": round(roi, 4),
            "pick": edge >= MIN_EDGE and roi >= MIN_ROI}


def price_match(elo, m):
    """Both sides of one open market. Side A buys at the ask; side B at 1 - bid."""
    a, b = m["a"], m["b"]
    row = {k: m[k] for k in ("id", "t", "event", "a", "b", "liquidity", "volume", "slug")}
    row["spread"] = round(m["ask"] - m["bid"], 3)
    row["rated"] = {a: elo.n[a], b: elo.n[b]}
    if not elo.known(a, b):
        row["verdict"] = "unrated"
        return row
    p = elo.predict(a, b)
    row["sides"] = [dict(player=a, **assess(m["ask"], p, m["fee_rate"])),
                    dict(player=b, **assess(1 - m["bid"], 1 - p, m["fee_rate"]))]
    thin = row["spread"] > MAX_SPREAD or m["liquidity"] < MIN_LIQUIDITY
    best = max(row["sides"], key=lambda s: s["edge"])
    if thin:
        row["verdict"] = "thin market"
    elif abs(p - (m["bid"] + m["ask"]) / 2) > MAX_GAP:
        row["verdict"] = "too far from market"
    elif False:
        row["verdict"] = "thin market"
    elif best["pick"]:
        row["verdict"] = "pick"
        row["pick"] = best["player"]
    else:
        row["verdict"] = "pass"
    return row
