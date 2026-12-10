"""Build today's Edgeline board.

    python -m edgeline.daily            # fetch, rate, price, write docs/ and TODAY.md
    python -m edgeline.daily --offline  # reuse data/history.json and data/open.json (for tests)

Writes:
  data/history.json   every finished singles match (grows each run)
  data/picks_log.json every pick ever made, first price seen, graded when it settles
  docs/picks.json     today's board, record and model check
  docs/index.html     the page you open on your phone or desktop
  TODAY.md            the same board as text, readable in the GitHub app
"""
import argparse, datetime as dt, json, os, pathlib, re, sys, urllib.parse, urllib.request

from . import polymarket, model

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA, DOCS = ROOT / "data", ROOT / "docs"


def load(path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save(path, obj, indent=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=indent, ensure_ascii=False))


def save_history(state):
    """One match per line, so each day's commit stores only the new lines."""
    lines = ",\n".join(json.dumps(m, ensure_ascii=False, separators=(",", ":")) for m in state["matches"])
    (DATA / "history.json").write_text('{"cursor":' + json.dumps(state.get("cursor")) + ',"matches":[\n' + lines + "\n]}\n")


def grade(log, matches):
    """Settle logged picks against finished results. Profit is per $1 share."""
    result = {m["id"]: m for m in matches}
    for p in log:
        if p.get("result") or p["id"] not in result:
            continue
        m = result[p["id"]]
        winner = m["a"] if m["win"] == 0 else m["b"]
        cost = p["price"] + p["fee"]
        p["result"] = "win" if winner == p["player"] else "loss"
        p["profit"] = round((1 - cost) if p["result"] == "win" else -cost, 4)
    settled = [p for p in log if p.get("result")]
    wins = sum(p["result"] == "win" for p in settled)
    staked = sum(p["price"] + p["fee"] for p in settled)
    profit = sum(p["profit"] for p in settled)
    return {"picks": len(log), "settled": len(settled), "wins": wins, "losses": len(settled) - wins,
            "pending": len(log) - len(settled), "profit_per_share": round(profit, 3),
            "roi": round(profit / staked, 4) if staked else None}


def telegram(text):
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (token and chat):
        return False
    body = urllib.parse.urlencode({"chat_id": chat, "text": text, "disable_web_page_preview": "true"}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", body, timeout=30).read()
    return True


def mdx(s):
    """Text from Polymarket, made inert for Markdown tables."""
    return re.sub(r"([\\`*_{}\[\]()<>#+!|~])", r"\\\1", str(s))


def cents(x):
    return f"{x * 100:.0f}¢"


def pts(x):
    return f"{x * 100:+.1f}"


def text_board(board):
    """Plain text for TODAY.md and Telegram."""
    picks = [r for r in board["board"] if r["verdict"] == "pick"]
    lines = [f"Edgeline board, {board['date']}", ""]
    if picks:
        for r in picks:
            s = next(s for s in r["sides"] if s["player"] == r["pick"])
            lines.append(f"PICK  {s['player']} at {cents(s['price'])} (fair {cents(s['fair'])}, edge {pts(s['edge'])} pts)")
            lines.append(f"      {r['event']}")
    else:
        lines.append("No pick today: nothing cleared the 3-point bar after fees.")
    priced = [r for r in board["board"] if r.get("sides")]
    lines += ["", f"{len(priced)} matches priced, {len(picks)} picks."]
    rec = board["record"]
    if rec["settled"]:
        lines.append(f"Record: {rec['wins']}-{rec['losses']}, return {rec['roi'] * 100:+.1f}% on stake.")
    lines += ["", "Model estimates, not advice. 21+ where required. 1-800-GAMBLER."]
    return "\n".join(lines)


def markdown(board):
    md = [f"# Edgeline board: {board['date']}", "",
          f"Updated {board['generated']} UTC. Open the page: `docs/index.html` (or your GitHub Pages link).", ""]
    picks = [r for r in board["board"] if r["verdict"] == "pick"]
    md.append("## Picks" if picks else "## No pick today")
    md.append("")
    if not picks:
        md.append("Nothing cleared the 3-point bar after fees.")
    else:
        md += ["| Match | Pick | Price | Fair | Edge | Return | Starts (UTC) |", "|---|---|--:|--:|--:|--:|---|"]
        for r in picks:
            s = next(s for s in r["sides"] if s["player"] == r["pick"])
            md.append(f"| {mdx(r['event'])} | **{mdx(s['player'])}** | {cents(s['price'])} | {cents(s['fair'])} | {pts(s['edge'])} | "
                      f"{s['roi'] * 100:+.1f}% | {r['t'][11:16]} |")
    md += ["", "## Full board", "", "| Starts (UTC) | Match | Verdict | Best side | Price | Fair | Edge |", "|---|---|---|---|--:|--:|--:|"]
    for r in board["board"]:
        if r.get("sides"):
            s = max(r["sides"], key=lambda s: s["edge"])
            md.append(f"| {r['t'][11:16]} | {mdx(r['event'])} | {r['verdict']} | {mdx(s['player'])} | {cents(s['price'])} | {cents(s['fair'])} | {pts(s['edge'])} |")
        else:
            md.append(f"| {r['t'][11:16]} | {mdx(r['event'])} | {r['verdict']} | | | | |")
    rec, chk = board["record"], board["model_check"]
    md += ["", "## Record", ""]
    md.append(f"{rec['picks']} picks logged, {rec['settled']} settled: {rec['wins']} won, {rec['losses']} lost"
              + (f", return {rec['roi'] * 100:+.1f}% on stake." if rec["roi"] is not None else "."))
    if chk.get("n"):
        md += ["", "## Model check (last 90 days, out of sample)", "",
               f"{chk['n']} matches. Picked the winner {chk['accuracy'] * 100:.1f}% of the time. "
               f"Log loss {chk['log_loss']} (a coin flip scores {chk['log_loss_coin_flip']}; lower is better)."]
    md += ["", "_Model estimates, not betting advice. No result is guaranteed. 21+ where required. 1-800-GAMBLER._", ""]
    return "\n".join(md)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--hours", type=float, default=30)
    args = ap.parse_args(argv)

    state = load(DATA / "history.json", {"matches": [], "cursor": None})
    if args.offline:
        opens = load(DATA / "open.json", [])
    else:
        added = polymarket.fetch_history(state)
        print(f"history: +{added} matches, {len(state['matches'])} total", file=sys.stderr)
        save_history(state)
        opens = polymarket.fetch_open(args.hours)
        save(DATA / "open.json", opens)

    elo, preds = model.run(state["matches"])
    now = dt.datetime.now(dt.timezone.utc)
    since = (now - dt.timedelta(days=90)).isoformat()
    cal = load(DATA / "calibration.json", {})
    rows = sorted((model.price_match(elo, m, cal.get("w")) for m in opens), key=lambda r: r["t"])

    log = load(DATA / "picks_log.json", [])
    logged = {p["id"] for p in log}
    for r in rows:
        if r["verdict"] == "pick" and r["id"] not in logged:
            s = next(s for s in r["sides"] if s["player"] == r["pick"])
            log.append({"id": r["id"], "date": now.date().isoformat(), "t": r["t"], "event": r["event"],
                        "player": s["player"], "price": s["price"], "fair": s["fair"], "fee": s["fee"], "edge": s["edge"]})
    record = grade(log, state["matches"])
    save(DATA / "picks_log.json", log, indent=1)

    board = {"date": now.date().isoformat(), "generated": now.strftime("%Y-%m-%d %H:%M"),
             "rules": {"min_edge": model.MIN_EDGE, "max_spread": model.MAX_SPREAD,
                       "min_liquidity": model.MIN_LIQUIDITY, "min_matches": model.MIN_MATCHES},
             "backtest": {k: cal.get(k) for k in ("test", "rule_test", "test_from", "test_to")} if cal else None,
             "board": rows, "record": record, "recent_picks": log[-30:][::-1],
             "model_check": model.evaluate(preds, since), "history_matches": len(state["matches"])}
    save(DOCS / "picks.json", board, indent=1)
    template = (ROOT / "edgeline" / "page.html").read_text()
    payload = json.dumps(board, ensure_ascii=True).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    (DOCS / "index.html").write_text(template.replace("/*BOARD*/null", payload))
    (ROOT / "TODAY.md").write_text(markdown(board))
    text = text_board(board)
    print(text)
    # Telegram: once each morning, then again only when a new pick appears.
    sent = load(DATA / "sent.json", {"days": [], "ids": []})
    new = [r["id"] for r in rows if r["verdict"] == "pick" and r["id"] not in sent["ids"]]
    if not args.offline and (new or board["date"] not in sent["days"]):
        try:
            if telegram(text):
                sent["days"] = (sent["days"] + [board["date"]])[-60:]
                sent["ids"] = (sent["ids"] + new)[-500:]
                save(DATA / "sent.json", sent)
                print("sent to Telegram", file=sys.stderr)
        except Exception as e:  # a failed message must not lose the board
            print(f"telegram failed: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
