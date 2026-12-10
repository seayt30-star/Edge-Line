"""Polymarket tennis data: finished match results (for ratings) and today's open match prices."""
import gzip, json, math, re, time, urllib.request, urllib.parse, datetime as dt

API = "https://gamma-api.polymarket.com"
UA = {"User-Agent": "edgeline-picks/1.0", "Accept-Encoding": "gzip"}


def _get(path, **params):
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw)
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))


def parse_time(s):
    if not s:
        return None
    s = s.replace(" ", "T").replace("Z", "+00:00")
    if s.endswith("+00"):
        s += ":00"
    try:
        return dt.datetime.fromisoformat(s)
    except ValueError:
        return None


def _floats(v):
    try:
        return [float(x) for x in (json.loads(v) if isinstance(v, str) else v)]
    except Exception:
        return []


def _names(v):
    try:
        return json.loads(v) if isinstance(v, str) else list(v)
    except Exception:
        return []


_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]")


def clean(s, most=120):
    """Outside text: no control or direction characters, bounded length."""
    return _CTRL.sub("", str(s or ""))[:most].strip()


def unit(x):
    """A price must be a real number between 0 and 1."""
    x = float(x)
    if not math.isfinite(x) or not 0.0 <= x <= 1.0:
        raise ValueError(x)
    return x


def singles(names):
    return len(names) == 2 and not any("/" in n for n in names)


def match_rows(events):
    """Yield one dict per singles moneyline market in the events."""
    for e in events:
        title = clean(e.get("title"), 200)
        for m in e.get("markets", []) or []:
            if m.get("sportsMarketType") != "moneyline":
                continue
            names = [clean(n, 80) for n in _names(m.get("outcomes"))]
            if not singles(names) or not all(names):
                continue
            yield e, title, m, names


def fetch_history(state):
    """Add newly resolved singles matches to state['matches']; state['cursor'] resumes the walk."""
    seen = {r["id"] for r in state["matches"]}
    cursor, added = state.get("cursor"), 0
    while True:
        params = {"tag_slug": "tennis", "closed": "true", "limit": 500}
        if cursor:
            params["after_cursor"] = cursor
        page = _get("/events/keyset", **params)
        for e, title, m, names in match_rows(page.get("events", [])):
            prices = _floats(m.get("outcomePrices"))
            start = parse_time(m.get("gameStartTime") or e.get("startDate"))
            if m["id"] in seen or len(prices) != 2 or start is None or sorted(prices) != [0.0, 1.0]:
                continue  # unresolved, voided or 50/50 refunds are skipped
            state["matches"].append({"id": clean(m["id"], 40), "t": start.isoformat(), "event": title,
                                     "a": names[0], "b": names[1], "win": 0 if prices[0] == 1.0 else 1,
                                     "tok": clean((_names(m.get("clobTokenIds")) or [""])[0], 100) or None})
            seen.add(m["id"])
            added += 1
        nxt = page.get("next_cursor")
        if not nxt or not page.get("events"):
            break
        cursor = nxt
        state["cursor"] = cursor
    state["matches"].sort(key=lambda r: r["t"])
    return added


def fetch_open(hours=30):
    """Singles moneyline markets that start within the next `hours`, with live bid/ask."""
    now = dt.datetime.now(dt.timezone.utc)
    out, offset = [], 0
    while offset < 2000:
        page = _get("/events", tag_slug="tennis", closed="false", limit=50, offset=offset)
        if not page:
            break
        for e, title, m, names in match_rows(page):
            start = parse_time(m.get("gameStartTime"))
            if not start or not (now < start < now + dt.timedelta(hours=hours)):
                continue
            if m.get("closed") or not m.get("acceptingOrders", True):
                continue
            bid, ask = m.get("bestBid"), m.get("bestAsk")
            if bid is None or ask is None:
                continue
            fee = (m.get("feeSchedule") or {}).get("rate", 0.05) if m.get("feesEnabled", True) else 0.0
            try:
                bid, ask = unit(bid), unit(ask)
            except (TypeError, ValueError):
                continue
            if bid > ask:
                continue
            out.append({"id": clean(m["id"], 40), "t": start.isoformat(), "event": title, "a": names[0], "b": names[1],
                        "bid": float(bid), "ask": float(ask), "fee_rate": float(fee),
                        "liquidity": float(m.get("liquidityNum") or 0), "volume": float(m.get("volumeNum") or 0),
                        "slug": clean(e.get("slug"), 200)})
        offset += 50
    return out
