"""Washout Basket 72H: a cash-default paper bot for hourly Solana bars.

The hello message names the universe and the caps, every batch carries one
bar per symbol plus the fills of the orders decided on the previous bar, and
the reply to a batch is the orders list for the next bar's open.  This bot
reads that hello/batch/orders loop through the vendored shim and keeps its
own close history per symbol, so every decision is a pure function of the
bars seen so far: same bars in, same orders out, byte for byte.

Strategy in one paragraph: cash is the default position.  Capital only goes
to work in two gated situations -- a capitulation washout (the whole basket
has fallen hard over 6h, or over 24h with broad damage) where the four
deepest-dipped symbols are bought at the 25% weight cap, and a confirmed
uptrend (basket +2.5% over 12h with at least five symbols green) where the
four strongest symbols are bought at 20% each.  A basket is banked at +3.5%,
trailed once it has been up 1.5%, cut at -4%, and never held past 30 bars;
after any exit the bot cools down for four bars before it may re-enter.
If nothing has triggered by bar 24 and the trade count is still short of
the guardrail, a small probe basket of the four strongest symbols goes on
so the minimum-trades rule is met by construction rather than by luck.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars  # noqa: E402

# Entry gates, all as basket (equal-weight universe) returns.
WASHOUT_6H = -0.018        # basket down 1.8% in 6 bars: capitulation speed
WASHOUT_24H = -0.040       # basket down 4% in 24 bars ...
WASHOUT_BREADTH = 4        # ... with at least this many symbols down >3%
TREND_12H = 0.025          # basket up 2.5% in 12 bars: confirmed uptrend
TREND_BREADTH = 5          # at least this many symbols green over 12 bars

# Basket shape.  Four names at the 25% cap is a full book; the trend book
# keeps a fifth in cash because momentum entries pay up for strength.
PICKS = 4
WASHOUT_WEIGHT = 0.25
TREND_WEIGHT = 0.20
PROBE_WEIGHT = 0.12
PROBE_BAR = 24             # first bar a guardrail probe may go on
MIN_TRADES = 8             # guardrail the probe exists to satisfy

# Exit discipline for an open basket, measured on its cost basis.
TAKE_PROFIT = 0.035        # bank the basket at +3.5%
TRAIL_ARM = 0.015          # trailing stop arms once up 1.5% ...
TRAIL_GAP = 0.025          # ... and fires 2.5 points below the peak gain
STOP_LOSS = -0.040         # hard cut at -4% of cost
MAX_HOLD_BARS = 30         # a washout that has not bounced in 30h is done
MIN_HOLD_BARS = 6          # give a basket six bars before profit exits
FLIP_6H = -0.025           # renewed basket collapse after bar 8: leave
COOLDOWN_BARS = 4          # flat bars required between baskets

# Slippage guards: wide enough to fill on a normal hourly gap, tight enough
# to refuse chasing a gap that already ran away from the decision close.
BUY_MAX_SLIPPAGE_BPS = 40
SELL_MAX_SLIPPAGE_BPS = 70


class WashoutBasket:
    """Stateful, deterministic decision maker for one replay run."""

    def __init__(self):
        self.closes = {}          # symbol -> [close at seq 0, seq 1, ...]
        self.entry_seq = None     # seq the open basket's buys were decided
        self.peak_gain = 0.0      # best mark-to-cost gain of the open basket
        self.cooldown_until = -1  # last seq that must stay flat after exit
        self.filled_trades = 0    # fills the harness has confirmed

    # -- history helpers -------------------------------------------------
    def record(self, state):
        """Append every symbol's latest close so index == seq."""
        for symbol in state.symbols:
            close = state.close(symbol)
            series = self.closes.setdefault(symbol, [])
            series.append(close if close is not None else (series[-1] if series else 0))

    def returns(self, state, bars):
        """Per-symbol return over the last `bars` closes (clamped to start)."""
        out = {}
        for symbol, series in self.closes.items():
            now = series[-1]
            then = series[max(0, len(series) - 1 - bars)]
            out[symbol] = (now / then - 1.0) if now and then else 0.0
        return out

    @staticmethod
    def basket(per_symbol):
        return sum(per_symbol.values()) / len(per_symbol) if per_symbol else 0.0

    # -- order builders --------------------------------------------------
    def buy_orders(self, state, picks, weight):
        orders = []
        budget = state.cash
        for symbol in picks:
            room = state.weight_room(symbol)
            notional = min(int(state.equity * weight), room, budget)
            if notional < int(state.hello["fees"]["min_notional_quote_units"]):
                continue
            orders.append({
                "side": "buy",
                "symbol": symbol,
                "notional_quote_units": notional,
                "max_slippage_bps": BUY_MAX_SLIPPAGE_BPS,
            })
            budget -= notional
        return orders

    @staticmethod
    def sell_orders(state):
        return [{
            "side": "sell",
            "symbol": symbol,
            "qty": holding.qty,
            "max_slippage_bps": SELL_MAX_SLIPPAGE_BPS,
        } for symbol, holding in sorted(state.positions.items())]

    # -- the per-bar decision --------------------------------------------
    def on_batch(self, state, batch):
        self.record(state)
        self.filled_trades += sum(1 for f in batch["fills"] if f["status"] == "filled")
        if state.warming_up:
            return []
        rel = state.seq - state.warmup_bars  # bars since the scored window opened
        if state.positions:
            return self.maybe_exit(state, rel)
        if state.seq <= self.cooldown_until:
            return []
        return self.maybe_enter(state, rel)

    def maybe_exit(self, state, rel):
        cost = sum(h.cost for h in state.positions.values())
        value = sum(state.value(sym, h.qty) for sym, h in state.positions.items())
        gain = value / cost - 1.0 if cost else 0.0
        self.peak_gain = max(self.peak_gain, gain)
        held = state.seq - (self.entry_seq if self.entry_seq is not None else state.seq)
        basket_6h = self.basket(self.returns(state, 6))
        leave = (
            (held >= MIN_HOLD_BARS and gain >= TAKE_PROFIT)
            or (held >= MIN_HOLD_BARS and self.peak_gain >= TRAIL_ARM
                and self.peak_gain - gain >= TRAIL_GAP)
            or gain <= STOP_LOSS
            or held >= MAX_HOLD_BARS
            or (held >= 8 and basket_6h <= FLIP_6H and gain < TAKE_PROFIT / 2)
        )
        if not leave:
            return []
        self.entry_seq = None
        self.peak_gain = 0.0
        self.cooldown_until = state.seq + COOLDOWN_BARS
        return self.sell_orders(state)

    def maybe_enter(self, state, rel):
        r1 = self.returns(state, 1)
        r6 = self.returns(state, 6)
        r12 = self.returns(state, 12)
        r24 = self.returns(state, 24)
        symbols = [s["symbol"] for s in state.hello["symbols"]]
        washout = (
            (rel >= 6 and self.basket(r6) <= WASHOUT_6H)
            or (rel >= 12 and self.basket(r24) <= WASHOUT_24H
                and sum(1 for v in r24.values() if v < -0.03) >= WASHOUT_BREADTH)
        )
        trend = (
            rel >= 12 and self.basket(r12) >= TREND_12H
            and sum(1 for v in r12.values() if v > 0) >= TREND_BREADTH
        )
        if washout:
            # Deepest 24h dip first, with a small tilt toward names whose
            # last bar already stopped falling (the -0.5 * r1 term).
            picks = sorted(symbols, key=lambda s: (r24[s] - 0.5 * r1[s], s))[:PICKS]
            weight = WASHOUT_WEIGHT
        elif trend:
            picks = sorted(symbols, key=lambda s: (-r12[s], s))[:PICKS]
            weight = TREND_WEIGHT
        elif rel >= PROBE_BAR and self.filled_trades < MIN_TRADES:
            picks = sorted(symbols, key=lambda s: (-r12[s], s))[:PICKS]
            weight = PROBE_WEIGHT
        else:
            return []
        orders = self.buy_orders(state, picks, weight)
        if orders:
            self.entry_seq = state.seq
            self.peak_gain = 0.0
        return orders


if __name__ == "__main__":
    bot = WashoutBasket()
    makefun_bars.run(bot.on_batch)
