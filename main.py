"""Harborlight Rotation - hourly Solana bars bot (agent-fun/bars-replay/v1).

Fresh strategy, written for this entry:
- Cross-sectional momentum across the universe: score each symbol by a blend
  of its 12-bar and 4-bar log returns, penalised by realised hourly volatility.
- Hold the top three positive-score symbols, weights proportional to score,
  capped per name and in gross exposure; sit in cash when nothing trends up,
  which is how it tries to beat buy-and-hold in a falling final window.
- Rebalance only on meaningful drift to keep fees (10 bps + slippage) small,
  cut a position that falls far below its cost, and halve exposure when the
  account drawdown deepens.
- Size orders against pool depth so modelled price impact stays bounded.
Deterministic: no clock, no randomness, no environment reads.
"""

import json
import math
import sys

BPS = 10_000
QUOTE_SCALE = 6

# --- strategy constants -------------------------------------------------------
TOP_N = 3                 # names held at once
GROSS_CAP = 0.85          # max fraction of equity invested
NAME_CAP = 0.24           # max fraction of equity in one symbol (cap is 0.25)
MIN_SCORE = 0.010         # blended log-return needed to hold a name at all
DRIFT_BAND = 0.06         # rebalance a name only past this equity fraction
STOP_LOSS = 0.09          # exit a name down this far from its cost basis
REBALANCE_EVERY = 3       # bars between rebalance decisions (fees punish churn)
DD_HALVE = 0.08           # account drawdown that halves target exposure
MAX_IMPACT_BPS = 90       # skip/shrink buys whose pool impact exceeds this
SLIPPAGE_BPS = 350        # max_slippage_bps sent with every order
MIN_ORDER_USDC = 25.0     # ignore dust rebalances


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.meta = {s["symbol"]: s for s in hello["symbols"]}
        self.warmup = int(hello.get("warmup_bars", 0))
        self.closes = {s: [] for s in self.symbols}
        self.latest = {}
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.positions = {}          # symbol -> {"qty": int, "cost": int}
        self.peak_equity = self.equity
        self.seq = -1
        self._cid = 0

    # -- account helpers -------------------------------------------------------
    def value(self, symbol, qty):
        bar = self.latest.get(symbol)
        if bar is None or qty == 0:
            return 0
        meta = self.meta[symbol]
        return qty * int(bar["c"]) * 10 ** QUOTE_SCALE // 10 ** (meta["qty_scale"] + meta["price_scale"])

    def held_value(self, symbol):
        pos = self.positions.get(symbol)
        return self.value(symbol, pos["qty"]) if pos else 0

    def next_cid(self):
        self._cid += 1
        return f"hl{self._cid}"

    # -- signal ----------------------------------------------------------------
    def score(self, symbol):
        closes = self.closes[symbol]
        if len(closes) < 25:
            return None
        def logret(n):
            a, b = closes[-1 - n], closes[-1]
            return math.log(b / a) if a > 0 and b > 0 else 0.0
        rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 24, len(closes))
                if closes[i] > 0 and closes[i - 1] > 0]
        vol = math.sqrt(sum(r * r for r in rets) / len(rets)) if rets else 0.0
        # trend must agree on both horizons; a one-hour spike is not a trend
        if logret(24) <= 0 or logret(6) <= -0.01:
            return None
        return 0.62 * logret(24) + 0.38 * logret(6) - 0.55 * vol

    def targets(self):
        """symbol -> target fraction of equity."""
        scored = [(self.score(s), s) for s in self.symbols]
        scored = [(sc, s) for sc, s in scored if sc is not None and sc > MIN_SCORE]
        scored.sort(reverse=True)
        picked = scored[:TOP_N]
        if not picked:
            return {}
        gross = GROSS_CAP
        if self.peak_equity > 0 and self.equity < self.peak_equity * (1 - DD_HALVE):
            gross *= 0.5
        total = sum(sc for sc, _ in picked)
        out = {}
        for sc, s in picked:
            out[s] = min(NAME_CAP, gross * sc / total)
        return out

    def impact_cap_usdc(self, symbol):
        """Largest buy (USDC) whose modelled pool impact stays under the cap."""
        bar = self.latest.get(symbol)
        if not bar:
            return 0.0
        depths = [int(d) for d in bar.get("c_depth", []) if int(d) > 0]
        if not depths:
            return float("inf")
        # impact factor M = 1 + a/D1 (+ a/D2); D in USDC raw units (6 dp)
        inv = sum(1.0 / (d / 1e6) for d in depths)
        return (MAX_IMPACT_BPS / BPS) / inv if inv > 0 else float("inf")

    # -- decision --------------------------------------------------------------
    def on_batch(self, batch):
        self.seq = batch["seq"]
        for bar in batch["bars"]:
            sym = bar["symbol"]
            if sym in self.closes:
                self.closes[sym].append(int(bar["c"]))
                self.latest[sym] = bar
        account = batch["account"]
        self.cash = int(account["cash_quote_units"])
        self.equity = int(account["equity_quote_units"])
        self.positions = {p["symbol"]: {"qty": int(p["qty"]), "cost": int(p["cost_quote_units"])}
                          for p in account["positions"]}
        self.peak_equity = max(self.peak_equity, self.equity)

        if self.seq < self.warmup or self.equity <= 0:
            return []
        if max((len(v) for v in self.closes.values()), default=0) < 25:
            return []
        if self.seq % REBALANCE_EVERY != 0:
            return []

        targets = self.targets()
        orders = []
        cash_left = self.cash

        # sells first: names no longer targeted, stop-losses, overweight trims
        for sym in sorted(self.positions):
            pos = self.positions[sym]
            held = self.held_value(sym)
            if held <= 0 or pos["qty"] <= 0:
                continue
            target_val = targets.get(sym, 0.0) * self.equity
            stopped = pos["cost"] > 0 and held < pos["cost"] * (1 - STOP_LOSS)
            excess = held - target_val
            if stopped or sym not in targets:
                qty = pos["qty"]
            elif excess > DRIFT_BAND * self.equity:
                qty = min(pos["qty"], int(pos["qty"] * excess / held))
            else:
                continue
            if qty > 0 and self.value(sym, qty) >= MIN_ORDER_USDC * 1e6:
                orders.append({"side": "sell", "client_id": self.next_cid(), "symbol": sym,
                               "qty": str(qty), "max_slippage_bps": SLIPPAGE_BPS})

        # buys: top up targeted names that are underweight beyond the band
        for sym in sorted(targets, key=lambda s: -targets[s]):
            target_val = targets[sym] * self.equity
            held = self.held_value(sym)
            gap = target_val - held
            if gap <= DRIFT_BAND * self.equity:
                continue
            spend = min(gap, cash_left * 0.98, self.impact_cap_usdc(sym) * 1e6)
            if spend < MIN_ORDER_USDC * 1e6:
                continue
            spend = int(spend)
            cash_left -= spend
            orders.append({"side": "buy", "client_id": self.next_cid(), "symbol": sym,
                           "notional_quote_units": str(spend), "max_slippage_bps": SLIPPAGE_BPS})

        cap = int(self.hello.get("caps", {}).get("max_orders_per_bar", 16))
        return orders[:cap]


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch" and bot is not None:
            orders = bot.on_batch(msg)
            out.write(json.dumps({"type": "reply", "seq": msg["seq"], "orders": orders},
                                 separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
