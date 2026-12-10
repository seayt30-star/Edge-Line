"""Backtest the pick rule against real pre-match Polymarket prices.

    python -m edgeline.backtest --days 120

For each finished match in the window where both players were rated, it takes
the Polymarket price 30 minutes before the start, makes the prediction the model
would have made then (no peeking), applies the pick rule and settles the bet.
It also asks the deeper question: does the model add anything the market price
does not already know? (A logistic fit of the result on both.)
"""
import argparse, concurrent.futures as cf, datetime as dt, gzip, json, math, pathlib, sys, urllib.request

from . import model

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
URL = "https://data-api.polymarket.com/v2/prices-history?token_id={tok}&as_of={ts}"
HALF_SPREAD = 0.01  # we buy at the ask, about 1c above the quoted price


def price_before(tok, t_iso, minutes=30):
    ts = int(dt.datetime.fromisoformat(t_iso).timestamp()) - minutes * 60
    req = urllib.request.Request(URL.format(tok=tok, ts=ts), headers={"User-Agent": "edgeline-picks/1.0", "Accept-Encoding": "gzip"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                b = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    b = gzip.decompress(b)
            rows = json.loads(b).get("data") or []
            return rows[-1]["price"] if rows else None
        except Exception:
            if attempt == 2:
                return None


def logit(p):
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def fit_logistic(X, y, iters=60):
    """Newton's method for a small logistic regression (no numpy needed)."""
    k = len(X[0])
    w = [0.0] * k
    for _ in range(iters):
        g = [0.0] * k
        H = [[0.0] * k for _ in range(k)]
        for xi, yi in zip(X, y):
            z = sum(a * b for a, b in zip(w, xi))
            p = 1 / (1 + math.exp(-max(min(z, 30), -30)))
            for i in range(k):
                g[i] += (yi - p) * xi[i]
                for j in range(k):
                    H[i][j] += p * (1 - p) * xi[i] * xi[j]
        # solve H d = g (Gaussian elimination)
        M = [H[i][:] + [g[i]] for i in range(k)]
        for c in range(k):
            piv = max(range(c, k), key=lambda r: abs(M[r][c]))
            M[c], M[piv] = M[piv], M[c]
            for r in range(k):
                if r != c and M[c][c]:
                    f = M[r][c] / M[c][c]
                    M[r] = [a - f * b for a, b in zip(M[r], M[c])]
        d = [M[i][k] / M[i][i] if M[i][i] else 0 for i in range(k)]
        w = [a + b for a, b in zip(w, d)]
        if max(abs(x) for x in d) < 1e-8:
            break
    return w


def log_loss(rows):
    return -sum(y * math.log(max(p, 1e-9)) + (1 - y) * math.log(max(1 - p, 1e-9)) for p, y in rows) / len(rows)


def simulate(rows, blend=model.BLEND, min_edge=model.MIN_EDGE, min_roi=model.MIN_ROI, max_gap=1.0):
    """Flat $1-per-share bets on every side the rule would pick."""
    n = wins = 0
    cost = profit = 0.0
    for r in rows:
        for price, p, won in ((r["mkt"] + HALF_SPREAD, r["model"], r["y"] == 1),
                              (1 - r["mkt"] + HALF_SPREAD, 1 - r["model"], r["y"] == 0)):
            if not 0.03 < price < 0.97 or abs(p - price) > max_gap:
                continue
            working = price + blend * (p - price)
            f = model.fee(0.05, price)
            if working - price - f >= min_edge and working / (price + f) - 1 >= min_roi:
                n += 1
                wins += won
                cost += price + f
                profit += (1 - price - f) if won else -(price + f)
    return {"bets": n, "wins": wins, "roi": round(profit / cost, 4) if cost else None, "profit_per_share": round(profit, 2)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=120)
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args(argv)

    matches = json.loads((DATA / "history.json").read_text())["matches"]
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=args.days)).isoformat()
    elo, todo = model.Elo(), []
    for m in matches:
        if m["t"] >= cutoff and m.get("tok") and elo.known(m["a"], m["b"]):
            todo.append({"id": m["id"], "t": m["t"], "tok": m["tok"], "model": elo.predict(m["a"], m["b"]),
                         "y": 1 if m["win"] == 0 else 0})
        elo.update(m["a"], m["b"], m["win"] == 0)

    cache_path = DATA / "prices.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    need = [r for r in todo if r["id"] not in cache]
    print(f"{len(todo)} rated matches in window, fetching {len(need)} prices", file=sys.stderr)
    with cf.ThreadPoolExecutor(args.workers) as ex:
        for i, (r, p) in enumerate(zip(need, ex.map(lambda r: price_before(r["tok"], r["t"]), need))):
            cache[r["id"]] = p
            if i % 1000 == 999:
                cache_path.write_text(json.dumps(cache))
                print(f"  {i + 1}", file=sys.stderr)
    cache_path.write_text(json.dumps(cache))

    rows = [dict(r, mkt=cache[r["id"]]) for r in todo if cache.get(r["id"]) is not None and 0.02 < cache[r["id"]] < 0.98]
    rows.sort(key=lambda r: r["t"])
    half = len(rows) // 2
    report = {"matches": len(rows), "window_days": args.days,
              "log_loss_market": round(log_loss([(r["mkt"], r["y"]) for r in rows]), 4),
              "log_loss_model": round(log_loss([(r["model"], r["y"]) for r in rows]), 4)}
    X = [[1.0, logit(r["mkt"]), logit(r["model"]) - logit(r["mkt"])] for r in rows[:half]]
    w = fit_logistic(X, [r["y"] for r in rows[:half]])
    report["weight_on_model_beyond_market"] = round(w[2], 3)
    comb = [(1 / (1 + math.exp(-(w[0] + w[1] * logit(r["mkt"]) + w[2] * (logit(r["model"]) - logit(r["mkt"]))))), r["y"]) for r in rows[half:]]
    report["log_loss_test_market"] = round(log_loss([(r["mkt"], r["y"]) for r in rows[half:]]), 4)
    report["log_loss_test_combined"] = round(log_loss(comb), 4)
    report["rule_now_all"] = simulate(rows)
    report["rule_now_first_half"] = simulate(rows[:half])
    report["rule_now_second_half"] = simulate(rows[half:])
    grid = []
    for blend in (0.1, 0.2, 0.3, 0.45, 0.6):
        for gap in (0.08, 0.15, 1.0):
            grid.append({"blend": blend, "max_gap": gap, "train": simulate(rows[:half], blend=blend, max_gap=gap),
                         "test": simulate(rows[half:], blend=blend, max_gap=gap)})
    report["grid"] = grid
    (DATA / "backtest.json").write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != "grid"}, indent=1))
    for g in grid:
        print(g["blend"], g["max_gap"], "train", g["train"], "test", g["test"])


if __name__ == "__main__":
    main()
