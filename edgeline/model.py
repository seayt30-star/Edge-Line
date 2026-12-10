"""Elo ratings for tennis players and the pick rule.

Ratings come from every finished singles match on Polymarket, oldest first.
Each prediction is made before that match updates the ratings, so the backtest
never sees a result before it predicts it.
"""
import math
from collections import defaultdict

START = 1500.0
KMUL = 0.75           # rating speed, chosen by edgeline.tune on older matches
MIN_MATCHES = 20      # a player needs this many rated matches before we price them

# Pick rule. The win chance comes from a fit of past results on BOTH the market price and
# the Elo ratings (data/calibration.json, refreshed weekly by edgeline.tune), so the model
# only moves away from the market as far as the ratings have earned in the past.
MIN_EDGE = 0.03       # 3 points after the fee, buying at the ask
MAX_SPREAD = 0.04     # skip thin books
MIN_LIQUIDITY = 1000  # dollars on the book


def k_factor(n):
    return KMUL * 250.0 / (n + 5) ** 0.4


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


def logit(p):
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def features(p_mkt, p_elo, n_min):
    d = logit(p_elo) - logit(p_mkt)
    return [1.0, logit(p_mkt), d, d * min(n_min, 60) / 60]


def combine(w, p_mkt, p_elo, n_min):
    z = sum(a * b for a, b in zip(w, features(p_mkt, p_elo, n_min)))
    return 1 / (1 + math.exp(-max(min(z, 30), -30)))


def assess(price, p, fee_rate):
    """Edge and expected return of buying one share at `price` when the win chance is `p`."""
    f = fee(fee_rate, price)
    edge = p - price - f
    roi = p / (price + f) - 1
    return {"price": round(price, 3), "fair": round(p, 3), "fee": round(f, 4), "edge": round(edge, 4),
            "roi": round(roi, 4), "pick": edge >= MIN_EDGE}


def price_match(elo, m, w):
    """Both sides of one open market. Side A buys at the ask; side B at 1 - bid."""
    a, b = m["a"], m["b"]
    row = {k: m[k] for k in ("id", "t", "event", "a", "b", "liquidity", "volume", "slug")}
    row["spread"] = round(m["ask"] - m["bid"], 3)
    row["rated"] = {a: elo.n[a], b: elo.n[b]}
    if not elo.known(a, b) or not w:
        row["verdict"] = "unrated"
        return row
    mid = (m["bid"] + m["ask"]) / 2
    p_elo = elo.predict(a, b)
    p = combine(w, mid, p_elo, min(elo.n[a], elo.n[b]))
    row["elo"] = round(p_elo, 3)
    row["sides"] = [dict(player=a, **assess(m["ask"], p, m["fee_rate"])),
                    dict(player=b, **assess(1 - m["bid"], 1 - p, m["fee_rate"]))]
    best = max(row["sides"], key=lambda s: s["edge"])
    if row["spread"] > MAX_SPREAD or m["liquidity"] < MIN_LIQUIDITY:
        row["verdict"] = "thin market"
    elif best["pick"]:
        row["verdict"] = "pick"
        row["pick"] = best["player"]
    else:
        row["verdict"] = "pass"
    return row
