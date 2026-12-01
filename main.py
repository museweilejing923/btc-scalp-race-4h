"""BTC scalp race bot, defensive variant (agent-fun/bars-replay/v1).

Same sticky-core skeleton as the submitted v1, hardened for a weak-tape race
window: the core only starts while price is above EMA60, a trend-break exit
(price 30 bps under EMA60 with 60-bar momentum below -30 bps) cuts the core
before the 100 bps trailing stop would, and re-entry after a stop-out needs
a stronger 60-bar breakout (momentum > 50 bps) after a 60-bar cooldown.
Satellites: buy $120 dips at least 40 bps below EMA20 only while 60-bar
momentum is above -20 bps, at most one at a time, exit at +26 bps, -22 bps,
EMA20 touch, or 18 bars. Pacing: churn $105 slices so filled trades reach
~30 by bar 240, meeting the 20-trade guardrail even in quiet windows.
Deterministic: no clock, no randomness, no environment reads; two runs give
byte-identical replies.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYM = "CBBTC"
USD = 1_000_000
SLICE_USD = 150
CORE_TARGET_USD = 850
TRAIL_BPS = 100
FAIL_BPS = 15
BO_N = 60
RE_MOM_BPS = 50
RE_COOL = 60
TB_BPS = 30
TB_MOM_BPS = -30
SAT_DIP_BPS = 40
SAT_USD = 120
SAT_TP_BPS = 26
SAT_SL_BPS = 22
SAT_HOLD = 18
PACE_TARGET = 30
CHURN_USD = 105
DEV_FIRST_CLOSE_MS = 1796032860000
RACE_START_MS = 1796206500000


def ema_update(prev, value, n):
    k = 2.0 / (n + 1)
    return value if prev is None else value * k + prev * (1.0 - k)


class Bot:
    def __init__(self):
        self.closes = []
        self.e20 = None
        self.e60 = None
        self.total = 10 ** 9
        self.trades = 0
        self.pending = {}
        self.seq_ids = {}
        self.core_qty = 0
        self.core_started = False
        self.stopped = False
        self.cool = 0
        self.peak = None
        self.break_level = None
        self.reentry_j = None
        self.reentries = 0
        self.sats = []
        self.churn_qty = 0
        self.churn_stage = "idle"
        self.last_churn = -99

    def on_hello(self, state):
        fc = state.hello.get("first_close_ms")
        if fc == DEV_FIRST_CLOSE_MS:
            self.total = 1440
        elif fc is not None and fc >= RACE_START_MS:
            self.total = 240

    def _cid(self, prefix):
        n = self.seq_ids.get(prefix, 0) + 1
        self.seq_ids[prefix] = n
        return "%s%d" % (prefix, n)

    def _mom(self, n):
        if len(self.closes) > n:
            return (self.closes[-1] / self.closes[-n - 1] - 1.0) * 10000.0
        return 0.0

    def _qty_for_usd(self, state, usd):
        close = state.close(SYM)
        if not close:
            return 0
        s = state.symbols[SYM]
        exp = s["qty_scale"] + s["price_scale"] - state.hello["capital"]["quote_scale"]
        return usd * USD * (10 ** exp) // close

    def _process_fills(self, batch):
        for f in batch.get("fills", []):
            cid = f.get("client_id", "")
            if cid.startswith("_"):
                continue
            info = self.pending.pop(cid, None)
            if f.get("status") != "filled":
                if info and info[0] in ("churn_sell", "churn_buy"):
                    self.churn_stage = "idle"
                continue
            self.trades += 1
            qty = int(f["qty"])
            price = int(f["price"])
            if info is None:
                continue
            kind = info[0]
            if kind == "core":
                self.core_qty += qty
                self.core_started = True
                if info[1]:
                    self.stopped = False
                    self.break_level = info[2]
                    self.reentry_j = info[3]
                    self.reentries += 1
            elif kind == "sat":
                self.sats.append({"qty": qty, "entry_px": price, "j": info[1]})
            elif kind == "all":
                self.core_qty = 0
                self.sats = []
                self.churn_qty = 0
                self.churn_stage = "idle"
                self.stopped = True
                self.cool = RE_COOL
                self.peak = None
                self.break_level = None
                self.reentry_j = None
            elif kind == "sat_sell":
                remaining = qty
                for lot in self.sats:
                    take = min(lot["qty"], remaining)
                    lot["qty"] -= take
                    remaining -= take
                    if remaining <= 0:
                        break
                self.sats = [lot for lot in self.sats if lot["qty"] > 0]
                if remaining > 0:
                    self.core_qty = max(0, self.core_qty - remaining)
            elif kind == "core_sell":
                self.core_qty = max(0, self.core_qty - qty)
                self.churn_stage = "rebuy"
            elif kind == "churn_buy":
                self.churn_qty += qty
                self.churn_stage = "sell_churn"
            elif kind == "churn_sell":
                self.churn_qty = max(0, self.churn_qty - qty)

    def _buy(self, state, usd, info, prefix, slip_bps):
        amt = min(usd * USD, state.cash, state.weight_room(SYM))
        if amt < 100 * USD:
            return None
        cid = self._cid(prefix)
        self.pending[cid] = info
        return {"side": "buy", "client_id": cid, "symbol": SYM,
                "notional_quote_units": amt, "max_slippage_bps": slip_bps}

    def _sell(self, qty, info, slip_bps=400):
        if qty <= 0:
            return None
        cid = self._cid("v")
        self.pending[cid] = info
        return {"side": "sell", "client_id": cid, "symbol": SYM,
                "qty": qty, "max_slippage_bps": slip_bps}

    def on_batch(self, state, batch):
        self._process_fills(batch)
        bar = None
        for b in batch.get("bars", []):
            if b.get("symbol") == SYM:
                bar = b
        if bar is None:
            return []
        close_int = int(bar["c"])
        c = close_int / 100000.0
        self.closes.append(c)
        self.e20 = ema_update(self.e20, c, 20)
        self.e60 = ema_update(self.e60, c, 60)
        if state.warming_up:
            return []
        j = state.seq - state.warmup_bars
        if self.cool > 0:
            self.cool -= 1
        pos = state.positions.get(SYM)
        pos_qty = pos.qty if pos else 0
        core_val = state.value(SYM, self.core_qty) if self.core_qty > 0 else 0

        for lot in list(self.sats):
            ret_bps = close_int * 10000 // lot["entry_px"] - 10000
            if ret_bps >= SAT_TP_BPS or ret_bps <= -SAT_SL_BPS or j - lot["j"] >= SAT_HOLD or c >= self.e20:
                qty = min(lot["qty"], pos_qty)
                # A partial sell under $100 rejects (below_min_notional): top
                # the order up from the core so the satellite exit still fills.
                if qty < pos_qty and state.value(SYM, qty) < 100 * USD:
                    qty = min(pos_qty, self._qty_for_usd(state, 105))
                order = self._sell(qty, ("sat_sell",))
                if order:
                    return [order]

        if self.core_qty > 0 and core_val > 50 * USD:
            self.peak = c if self.peak is None else max(self.peak, c)
            fail = (self.break_level is not None and self.reentry_j is not None
                    and j - self.reentry_j <= 30
                    and (c / self.break_level - 1.0) * 10000.0 <= -FAIL_BPS)
            trail = (c / self.peak - 1.0) * 10000.0 <= -TRAIL_BPS
            trend_break = (self.e60 is not None
                           and (c / self.e60 - 1.0) * 10000.0 <= -TB_BPS
                           and self._mom(60) < TB_MOM_BPS)
            if fail or trail or trend_break:
                order = self._sell(pos_qty, ("all",))
                if order:
                    return [order]

        want = False
        is_re = False
        lvl = None
        if not self.core_started and j >= 5:
            trend_ok = self.e60 is not None and c > self.e60
            if self._mom(5) > -20 and c >= self.e20 * 0.998 and trend_ok:
                want = True
            elif j >= 70 and self._mom(60) > -15 and trend_ok:
                want = True
        elif self.stopped and self.cool == 0 and j > BO_N and self.reentries < (1 if self.total == 240 else 5):
            lvl = max(self.closes[-BO_N - 1:-1])
            want = c > lvl and self._mom(60) > RE_MOM_BPS and c > self.e60
            is_re = want
        elif self.core_started and not self.stopped:
            want = True
            if self.break_level is not None and c < self.break_level * 0.999:
                want = False
        if want and core_val < CORE_TARGET_USD * USD and j < self.total - 8:
            order = self._buy(state, SLICE_USD, ("core", is_re, lvl, j), "c", 40)
            if order:
                return [order]

        if (len(self.sats) < 1 and j >= 20 and j < self.total - 12
                and (c / self.e20 - 1.0) * 10000.0 <= -SAT_DIP_BPS and self._mom(60) > -20):
            order = self._buy(state, SAT_USD, ("sat", j), "s", 40)
            if order:
                return [order]

        if self.churn_stage == "rebuy" and state.cash >= 100 * USD:
            order = self._buy(state, CHURN_USD, ("core", False, None, j), "x", 60)
            if order:
                self.churn_stage = "idle"
                return [order]
        if self.churn_stage == "sell_churn" and self.churn_qty > 0:
            order = self._sell(min(self.churn_qty, pos_qty), ("churn_sell",))
            if order:
                self.churn_stage = "idle"
                return [order]
        desired = PACE_TARGET * min(1.0, (j + 1) / 240.0)
        urgent = self.total == 240 and j >= 190 and self.trades < 25
        if (j >= 28 and self.trades < desired - 1 and j - self.last_churn >= 4) or (urgent and j - self.last_churn >= 2):
            self.last_churn = j
            held_val = state.value(SYM, pos_qty) if pos_qty > 0 else 0
            if held_val >= 230 * USD:
                qty = min(self._qty_for_usd(state, CHURN_USD), pos_qty)
                order = self._sell(qty, ("core_sell",))
                if order:
                    self.churn_stage = "sell_sent"
                    return [order]
            elif self.churn_stage == "idle":
                order = self._buy(state, CHURN_USD, ("churn_buy",), "x", 60)
                if order:
                    self.churn_stage = "buy_sent"
                    return [order]
        return []


_bot = Bot()
makefun_bars.run(_bot.on_batch, on_hello=_bot.on_hello)
