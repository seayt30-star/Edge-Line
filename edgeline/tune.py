"""Try model variants and keep only what predicts better on matches it has not seen.

    python -m edgeline.tune

Uses data/history.json and the pre-match prices in data/prices.json
(fill them with `python -m edgeline.backtest`). Matches are split by time:
variants are chosen on the older 60% and judged on the newer 40%.
Writes data/calibration.json, which the daily board reads.
"""
import json, math, pathlib, sys
from collections import defaultdict

from .backtest import fit_logistic, log_loss, logit

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def elo_series(matches, kmul=1.0, base=250.0, min_n=10, decay_days=None):
    """Elo prediction (before the match) for every match, with optional rating decay toward the mean when idle."""
    r, n, last, out = defaultdict(lambda: 1500.0), defaultdict(int), {}, {}
    from datetime import datetime
    for m in matches:
        a, b = m["a"], m["b"]
        t = datetime.fromisoformat(m["t"]).timestamp()
        if decay_days:
            for x in (a, b):
                if x in last:
                    idle = (t - last[x]) / 86400
                    if idle > 30:
                        r[x] = 1500 + (r[x] - 1500) * math.exp(-(idle - 30) / decay_days)
        p = 1 / (1 + 10 ** ((r[b] - r[a]) / 400))
        if n[a] >= min_n and n[b] >= min_n:
            out[m["id"]] = (p, min(n[a], n[b]))
        y = 1.0 if m["win"] == 0 else 0.0
        r[a] += kmul * base / (n[a] + 5) ** 0.4 * (y - p)
        r[b] -= kmul * base / (n[b] + 5) ** 0.4 * (y - p)
        n[a] += 1
        n[b] += 1
        last[a] = last[b] = t
    return out


def features(p_mkt, p_elo, n_min):
    d = logit(p_elo) - logit(p_mkt)
    return [1.0, logit(p_mkt), d, d * min(n_min, 60) / 60]


def combined(w, x):
    z = sum(a * b for a, b in zip(w, x))
    return 1 / (1 + math.exp(-max(min(z, 30), -30)))


def main():
    hist = json.loads((DATA / "history.json").read_text())["matches"]
    prices = json.loads((DATA / "prices.json").read_text())
    priced = [m for m in hist if prices.get(m["id"]) is not None and 0.02 < prices[m["id"]] < 0.98]
    priced.sort(key=lambda m: m["t"])
    cut = int(len(priced) * 0.6)
    train_ids = {m["id"] for m in priced[:cut]}
    print(f"{len(priced)} matches with pre-match prices; train {cut}, test {len(priced) - cut}", file=sys.stderr)

    results = []
    for kmul in (0.5, 0.75, 1.0, 1.25):
        for min_n in (5, 10, 20):
            for decay in (None, 180):
                series = elo_series(hist, kmul=kmul, min_n=min_n, decay_days=decay)
                rows = [(prices[m["id"]], *series[m["id"]], 1 if m["win"] == 0 else 0, m["id"] in train_ids)
                        for m in priced if m["id"] in series]
                tr = [r for r in rows if r[4]]
                te = [r for r in rows if not r[4]]
                if len(tr) < 500 or len(te) < 300:
                    continue
                w = fit_logistic([features(r[0], r[1], r[2]) for r in tr], [r[3] for r in tr])
                ll_tr = log_loss([(combined(w, features(r[0], r[1], r[2])), r[3]) for r in tr])
                ll_tr_mkt = log_loss([(r[0], r[3]) for r in tr])
                results.append({"kmul": kmul, "min_n": min_n, "decay": decay, "w": w, "train_ll": ll_tr,
                                "train_gain": ll_tr_mkt - ll_tr,
                                "n_train": len(tr), "n_test": len(te),
                                "test_ll_combined": log_loss([(combined(w, features(r[0], r[1], r[2])), r[3]) for r in te]),
                                "test_ll_market": log_loss([(r[0], r[3]) for r in te]),
                                "test_ll_elo": log_loss([(r[1], r[3]) for r in te]),
                                "test_acc_market": sum((r[0] >= .5) == (r[3] == 1) for r in te) / len(te),
                                "test_acc_combined": sum((combined(w, features(r[0], r[1], r[2])) >= .5) == (r[3] == 1) for r in te) / len(te)})
    # choose on TRAIN only (lower is better), then report the test numbers honestly
    best = max(results, key=lambda r: r["train_gain"])  # most improvement over the market price, on older matches only
    for r in sorted(results, key=lambda r: r["test_ll_combined"])[:8]:
        print({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items() if k != "w"})
    print("chosen on train:", {k: (round(v, 4) if isinstance(v, float) else v) for k, v in best.items() if k != "w"})
    # the pick rule on the combined probability, judged on the newer 40% only
    from . import model
    series = elo_series(hist, kmul=best["kmul"], min_n=best["min_n"], decay_days=best["decay"])
    te = [m for m in priced[cut:] if m["id"] in series]
    rule = {}
    for min_edge in (0.01, 0.02, 0.03, 0.05):
        bets = wins = 0; cost = profit = 0.0
        for m in te:
            mkt = prices[m["id"]]; p_elo, n_min = series[m["id"]]
            pc = combined(best["w"], features(mkt, p_elo, n_min))
            for price, p, won in ((mkt + 0.01, pc, m["win"] == 0), (1 - mkt + 0.01, 1 - pc, m["win"] == 1)):
                f = model.fee(0.05, price)
                if 0.03 < price < 0.97 and p - price - f >= min_edge:
                    bets += 1; wins += won; cost += price + f; profit += (1 - price - f) if won else -(price + f)
        print(f"combined rule, edge >= {min_edge}: {bets} bets, {wins} won, return {profit / cost * 100 if cost else 0:+.1f}%")
        rule[str(min_edge)] = {"bets": bets, "wins": wins, "roi": round(profit / cost, 4) if cost else None}
    (DATA / "calibration.json").write_text(json.dumps({k: best[k] for k in ("kmul", "min_n", "decay", "w")} |
                                                      {"test": {k: round(best[k], 4) for k in best if k.startswith("test")}, "rule_test": rule,
                                                       "test_from": priced[cut]["t"][:10], "test_to": priced[-1]["t"][:10]}, indent=1))


if __name__ == "__main__":
    main()
