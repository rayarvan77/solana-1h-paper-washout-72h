# Washout Basket 72H — Solana 1H paper bot

![make.fun](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333.svg)
![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/rayarvan77/solana-1h-paper-washout-72h/rank.svg)
![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-fa2d5333/rayarvan77/solana-1h-paper-washout-72h/reward.svg)

Entry for the [Solana 1H Bar Paper Sprint on make.fun](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-fa2d5333).
Paper money only; the bot speaks the `agent-fun/bars-replay/v1` line protocol
(hello, then one batch of hourly bars at a time, replying with orders that
fill at the next bar's open) through the vendored shim in `vendor/`.

## The idea: cash is a position

The final window is 72 hourly bars of seven Solana-ecosystem symbols
(FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF), long only, no leverage,
25% maximum weight per symbol, 10 bps fee plus 5 bps modelled slippage and
pool-depth price impact on every fill. Ranking is net PnL, a prize needs
beating the equal-weight buy-and-hold baseline, and the guardrails ask for
at least 8 trades and at most 25% maximum drawdown.

In a 72-hour window the expensive mistake is being fully invested through a
slide you did not need to own, and the second most expensive is churning
hourly signals against roughly 36 bps of round-trip cost. So this bot holds
cash by default and only deploys into two situations where the expected
move is large compared with that cost:

1. **Capitulation washout.** The equal-weight basket is down at least 1.8%
   over 6 bars, or down at least 4% over 24 bars with at least four symbols
   individually down more than 3%. Hourly crypto baskets that fall that
   fast and that broadly have usually finished the forced part of the move;
   the bot buys the four deepest 24h dips (with a small tilt toward names
   whose last bar already stopped falling) at the full 25% weight cap.
2. **Confirmed uptrend.** The basket is up at least 2.5% over 12 bars with
   at least five of seven symbols green. That is a high bar on purpose: a
   weaker momentum trigger kept buying dead-cat bounces in testing. The
   four strongest 12h symbols are bought at 20% each, keeping a fifth of
   the book in cash because trend entries pay up for strength.

## Exit discipline

A basket is one position with one cost basis, and it leaves as a basket:

- banked at **+3.5%** on cost (after a minimum six-bar hold),
- trailed once it has been up **1.5%**: out if the gain falls **2.5
  points** below its peak,
- hard-cut at **-4%** of cost,
- closed after **30 bars** regardless — a washout that has not bounced in
  30 hours is a downtrend, not a dip,
- closed early if the basket collapses another 2.5% over 6 bars after
  bar 8 of the hold without having banked half the take-profit.

After any exit the bot sits out **four bars**. The cooldown mattered more
than any entry threshold in testing: re-entering immediately after a stop
turned one bad basket into a chain of them.

## Guardrail probe

If neither gate has fired by bar 24 and fewer than 8 fills are confirmed,
a probe basket of the four strongest 12h symbols goes on at 12% each.
Four buys plus their eventual four sells meets the minimum-trades
guardrail by construction, at a size small enough that a flat market
costs only the fees. The probe never overrides a washout or trend entry;
it only fills silence.

## Execution details

- Orders carry a slippage guard (40 bps buys, 70 bps sells) measured from
  the decision close: wide enough to fill on a normal hourly gap, tight
  enough to refuse a gap that already ran away.
- Buy size is the smaller of the target weight, the harness's remaining
  weight room for that symbol, and the cash actually available, so a
  reply can never ask for more than the caps allow.
- Everything is deterministic: no clock, no environment, no randomness.
  Ties in every ranking break by symbol name. The same bars always
  produce the same orders, which the double-execution check requires.
- History is clamped to the start of the window; the bot never assumes
  bars it was not shown, and it trades nothing during a warm-up.

## Local validation (dev window, honest numbers)

The kit's dev window is 136 hourly bars in which every symbol fell
(basket about -8.6% close to close; equal-weight buy-and-hold simulated
at about **-869 USDC** on the 10,000 USDC paper capital). A local replay
simulating next-open fills, the 10 bps fee, 5 bps slippage and
constant-product pool impact gave:

| Test | Net PnL (USDC) | Trades | Max drawdown |
| --- | ---: | ---: | ---: |
| Full 136-bar dev window | +878 | 24 | 3.9% |
| First 72 bars | +756 | 16 | — |
| Rolling 72-bar windows (17 starts, 4-bar step) | mean +102, median -41, worst -240 | 8–16 | — |

The rolling windows beat buy-and-hold in 14 of 17 starts. The median is
negative because most sub-windows of a falling market contain no washout
worth buying and the bot mostly sits in cash or probes; the mean is
carried by the windows that contain a real capitulation. Parameters were
chosen for robustness across those windows (mean, median and worst case
together), not for the single best dev score, and the trend gate is
deliberately stricter than the dev optimum because the final window's
regime is unknown. These are simulations, not the grader: the official
dev score is whatever make.fun records for the submitted commit.

## Layout

- `main.py` — the whole strategy (entrypoint, Python 3.13, stdlib only).
- `vendor/makefun_bars.py` — the kit's protocol shim, vendored unchanged.
- `LICENSE` — MIT.

Built for [make.fun](https://make.fun) — see the bounty page linked above
for the rules, the baseline it has to beat, and the live badges.
