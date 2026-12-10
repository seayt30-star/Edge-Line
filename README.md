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

1. **Ratings.** Elo for every player from every finished singles match on Polymarket.
2. **Win chance.** A logistic fit of past results on the live market price *and* the Elo ratings
   (`data/calibration.json`). The ratings only move the price as far as they have earned on past
   matches, and they count for more once both players have plenty of rated matches.
3. **Edge.** For each side, buying at the ask: `edge = win chance − price − fee`, with
   `fee = 0.05 × price × (1 − price)`. A pick needs **3 points or more**.
4. Skipped: players with fewer than 20 rated matches, spreads wider than 4¢, books under $1,000.

Every Monday the *Weekly tune* workflow fetches the newest pre-match prices, refits the weights on
older matches and re-tests them on newer ones (`python -m edgeline.backtest`, then `python -m edgeline.tune`).

## What the testing shows (10 Dec 2026)

- **First rule (Elo with a fixed blend): lost 4.4%** over 10,472 backtest bets against real
  pre-match prices. Elo alone is far worse at picking winners than the market. It was replaced.
- **Current rule: +3.7% over 248 bets** on matches from 29 Oct to 10 Dec that the fit never saw,
  buying at the price 30 minutes before the start plus 1¢ and the fee. Its winner predictions
  slightly beat the market's on the same matches (log loss 0.5668 against 0.5694).
- 248 bets is too few to rule out luck: a real edge of zero would often look like this.
  The pick log on the page is the real test. Judge it after a few hundred settled picks.

## Security

- The workflows run only on a schedule or when you press *Run workflow*, never on pull requests
  from other people. Each asks only for permission to commit to this repo.
- Third-party actions are pinned to exact commits; Dependabot proposes updates monthly.
- All text from Polymarket is cleaned (control characters removed, length capped) and prices are
  checked to be numbers between 0 and 1. The page escapes everything it shows, and the data it
  embeds cannot close the script tag.
- The Telegram token lives only in GitHub Secrets and is never printed or committed.
- Turn on two-factor sign-in for your GitHub account: it is the one thing that protects the repo.

## Run locally

```bash
python -m edgeline.daily
```

Python 3.10+ and no extra packages.
