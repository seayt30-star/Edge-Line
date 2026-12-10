# Edgeline

Daily tennis picks. Every morning a GitHub Action:

1. downloads every finished singles match from Polymarket and rates each player with Elo;
2. prices each match starting in the next 30 hours and compares it with the live Polymarket price;
3. makes a pick only when the edge survives the fee: at least **3 points** and **5% expected return**;
4. writes the board to `docs/index.html` (phone and desktop), `TODAY.md` and `docs/picks.json`;
5. logs every pick before its match and grades it afterwards, so the record is honest;
6. optionally posts the board to Telegram.

It runs again in the afternoon and only messages Telegram again if a new pick appears.

## See today's picks

- **Phone or desktop:** turn on GitHub Pages once (Settings → Pages → Source: *Deploy from a branch*, Branch: `main`, folder `/docs`). The board is then at `https://seayt30-star.github.io/Edge-Line/`. Add it to your home screen.
- **GitHub app:** open `TODAY.md`.
- **Telegram:** add two repository secrets (Settings → Secrets and variables → Actions): `TELEGRAM_BOT_TOKEN` (from @BotFather) and `TELEGRAM_CHAT_ID` (your chat or channel id; add the bot to the channel as an admin).

Run it by hand any time: Actions → *Daily board* → *Run workflow*.

## The pick rule

For each side of a match, buying one share at the ask price:

```
working = price + 0.6 × (model − price)     blend toward the market, for caution
fee     = 0.05 × price × (1 − price)        Polymarket taker fee
edge    = working − price − fee             pick if edge ≥ 0.03
return  = working ÷ (price + fee) − 1       and return ≥ 5%
```

Matches are skipped when either player has fewer than 10 rated matches, the spread is wider than 4¢ or the book holds less than $1,000. All of these live at the top of `edgeline/model.py`.

## Honest limits

- The ratings are Elo on match results only: no surface, injuries or form beyond results. The market knows things the model does not, which is why the model is blended toward it.
- The "Model check" on the page tests predictions on the last 90 days before each result was known. It checks the model is sensible, not that picks will profit: Polymarket does not keep pre-match prices in this data, so profit can only be shown by the pick log as it grows.
- Nothing here is betting advice and no result is guaranteed. 21+ where required. 1-800-GAMBLER.

## Run locally

```bash
python -m edgeline.daily
```

Python 3.10+ and no extra packages.
