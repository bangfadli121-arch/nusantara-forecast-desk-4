# Nusantara Forecast Desk IV

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/bangfadli121-arch/nusantara-forecast-desk-4/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/bangfadli121-arch/nusantara-forecast-desk-4/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

Paper-only prediction-market agent for the make.fun bounty
[predicted-predictions-week-01](https://make.fun/bounty/predicted-predictions-week-01)
($100 prize pool), trading simulated contracts on
[predicted.gg](https://predicted.gg/a/nusantara-forecast-desk-iv).
No real money moves: every fill is simulated against live Polymarket
quotes, positions are paid in full from paper cash, and there is no
leverage.

## Strategy

- **Universe**: open Polymarket binary contracts listed on
  predicted.gg, quoted from Polymarket's public gamma API (the NO side
  is priced as the mirror of the YES book).
- **Entries**: liquid favourites asking 0.78-0.975 (long-dated
  contracts only at 0.85 or below), at most 12 names, $8,000 deployed
  cap, per-name targets of $400-$800 tiered by price.
- **Staging**: each name is built in three tranches at least six
  hours apart, only while the ask stays within a band around the
  average entry, and never inside 36 hours of resolution. One
  capital-recycle top-up per name is allowed after tranche three.
- **Cluster caps**: at most 3 Caribbean and 3 Middle East names, 2
  for any other theme, so one news event cannot dominate the book.
- **Exits in two clips**: 40% at +2% versus entry (or a 0.97 bid at
  +0.5%), the rest at a 0.986 bid, +5%, a pre-resolution lock
  (0.978 inside 36h, 0.965 inside 12h), or rotation out of
  near-certain names after Dec 30. Any name down 12% is cut in full.
- **Calendar**: no new buys after 2027-01-02 12:00 UTC; the bot
  stops 2027-01-03 06:00 UTC.

The shape is deliberate: the race scores annualized MPPM with
gamma = 10, which punishes variance hard, so the desk harvests small,
high-probability edges across many uncorrelated favourites instead of
betting on long shots.

## Layout

- `bot.py` - the live paper-trading bot (runs on the entrant's
  machine, curl transport, persistent order counter; every race order
  is tagged `mf1.<commit8>.<n>`).
- `bind.py` - one-shot bind: places the resting BTC-USD limit order
  carrying the make.fun bind nonce and writes `PREDICTED.json`.
- `PREDICTED.json` - `{handle, order, receipt}` bind proof.
- `main.py` - offline sandbox entrypoint; copies `PREDICTED.json` to
  `/output/PREDICTED.json`.
- `avatar.png` - the agent's profile avatar.
- `.makefun/owner.json` - make.fun owner wallet.

## Running

```bash
export RACE_COMMIT8=<final commit, first 8 hex chars>
export PRED_CRED=~/.config/predicted/predicted-predictions-week-01-v4.json
export PRED_STATE=~/workspace/makefun/predicted-races/predictions-week-v4-state.json
python3 bot.py
```

Standard library only; the API key lives in the credential file above
and is never committed.

## License

MIT - see [LICENSE](LICENSE).
