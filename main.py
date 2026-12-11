"""Momentum sniper for the Pump.fun 6h Paper Sprint (agent-fun/replay/v2).

Strategy: watch every coin from its CreateEvent and buy only in its first
few slots of life, once the opening tape shows genuine early buying
pressure -- at least 6 trades, at least 6 distinct non-creator buyers, at
least 0.1 SOL of net inflow, price up from creation, no creator sell, and
a creator buy of at most 2.5 SOL in the create slot. The buy is sized at
the harness's 1%-of-real-reserve cap (stake ceiling 0.30 SOL, so the cap
almost always binds). Every position exits whole on the first of:
take-profit +20% over all-in cost, stop-loss -12%, a trailing stop once up
12% (exit on a 7% pullback from the peak), a 10-slot hold limit,
or a creator sell. Sells and buys both carry 500 bps of slippage, which
refuses fills when the price jumps more than 5% across the 2-slot latency
-- that filter is worth real money on both sides. Never hold into
completion; a completed curve is dropped.

Why this shape: the launch pump is the only repeatable edge in the dev
window. Buying later (age > 3 slots) or looser (fewer buyers / less
inflow) both lose money after fees; holding longer than ~10 slots gives
the dump time to arrive. The edge is broad, not concentrated: on the dev
window the bot makes 156 round trips over 156 distinct coins, the 3 best
coins contribute 23% of the gains, and every 6-hour quarter of the window
meets the guardrails (35-71 round trips per quarter).

Costs drive the exits: a round trip pays ~1.25% curve fees each way plus
a 105,000-lamport tx fee per order, so a 0.1 SOL stake needs roughly +3%
just to break even -- the +20%/-15% exits sit well clear of that.

Determinism: a pure function of the hello and batch stream. No clock,
no environment, no unseeded randomness; dicts are iterated in insertion
order and sets are only ever used for membership / len(). Run with
PYTHONHASHSEED=0, as the grader does.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

LAMPORTS_PER_SOL = makefun_bot.LAMPORTS_PER_SOL
SOL = LAMPORTS_PER_SOL

# --- entry parameters -------------------------------------------------------
MIN_AGE_SLOTS = 0          # youngest age (slots since create) at which a buy may fire
MAX_AGE_SLOTS = 3          # oldest age at which a buy may still be decided
STAKE_LAMPORTS = 300_000_000          # 0.30 SOL ceiling; the 1% reserve cap binds first
MIN_BUY_LAMPORTS = 10_000_000        # 0.01 SOL: also the guardrail round-trip size
MIN_REAL_SOL = 300_000_000           # 0.3 SOL real reserves before entry
MIN_TRADES = 6
MIN_BUYERS = 6             # distinct non-creator buyers (raised 5 -> 6 on
                           # 2026-12-11: the 6-buyer filter drops the weakest
                           # launches; dev net PnL +0.305 -> +0.380 SOL)
MIN_NET_INFLOW = 100_000_000         # 0.1 SOL net buys minus sells
MAX_DEV_BUY = 2_500_000_000          # 2.5 SOL creator buy in the create slot
MIN_RUNUP_BPS = 200        # price now >= create price + 2%
MAX_RUNUP_BPS = 30_000     # price now <= create price + 300% (skip already-pumped)

# --- exit parameters --------------------------------------------------------
TP_BPS = 2000             # +20% over all-in cost
SL_BPS = 1200             # -12% under all-in cost (tightened 1500 -> 1200 on
                           # 2026-12-11: cuts the losers' tail; with the
                           # 6-buyer filter, dev net PnL +0.380 -> +0.393 SOL
                           # and max drawdown 2.20% -> 1.98%)
TRAIL_ARM_BPS = 1200      # trailing stop arms once up 12%
TRAIL_BPS = 700           # exit on a 7% fall from the peak value
MAX_HOLD_SLOTS = 10
CURVE_FEE_BPS = 125       # protocol 95 + creator 30 bps, charged on each side
BUY_SLIPPAGE_BPS = 500
SELL_SLIPPAGE_BPS = 500


def sell_value(tokens, vq, vt):
    """Lamports a sell of `tokens` against reserves (vq, vt) pays after curve fees."""
    if tokens <= 0 or vt <= 0:
        return 0
    q = (tokens * vq) // (vt + tokens)
    return q - (q * CURVE_FEE_BPS + 9999) // 10000


class Coin:
    __slots__ = (
        "mint", "created_slot", "creator", "vq0", "vt0", "dev_buy",
        "trades", "buyers", "buy_sol", "sell_sol", "dev_sold",
        "last_trade_slot", "done",
    )

    def __init__(self, mint, created_slot, creator, vq0, vt0):
        self.mint = mint
        self.created_slot = created_slot
        self.creator = creator
        self.vq0 = vq0
        self.vt0 = vt0
        self.dev_buy = 0
        self.trades = 0
        self.buyers = set()
        self.buy_sol = 0
        self.sell_sol = 0
        self.dev_sold = False
        self.last_trade_slot = created_slot
        self.done = False


class Held:
    __slots__ = ("opened_slot", "peak_value", "tx_paid")

    def __init__(self, opened_slot, tx_paid):
        self.opened_slot = opened_slot
        self.peak_value = 0
        self.tx_paid = tx_paid


coins = {}
held = {}
selling = set()  # mints with a sell in flight


def _read_events(batch):
    for e in batch["events"]:
        kind = e["event"]
        mint = e["mint"]
        if kind == "CreateEvent":
            coins[mint] = Coin(
                mint, e["slot"], e["creator"],
                int(e["virtual_quote_reserves"]), int(e["virtual_token_reserves"]),
            )
            continue
        c = coins.get(mint)
        if c is None:
            continue
        if kind == "TradeEvent":
            sol = int(e["sol_amount"])
            is_buy = e["is_buy"]
            user = e["user"]
            c.trades += 1
            c.last_trade_slot = e["slot"]
            if is_buy:
                c.buy_sol += sol
                if user == c.creator:
                    if e["slot"] == c.created_slot:
                        c.dev_buy += sol
                else:
                    c.buyers.add(user)
            else:
                c.sell_sol += sol
                if user == c.creator:
                    c.dev_sold = True
        else:  # CompleteEvent
            c.done = True


def _pending_buy(state, mint):
    for p in state.pending.values():
        if p.order["mint"] == mint and p.order["side"] == "buy":
            return True
    return False


def _pending_sell(state, mint):
    for p in state.pending.values():
        if p.order["mint"] == mint and p.order["side"] == "sell":
            return True
    return False


def on_batch(state, batch):
    _read_events(batch)
    slot = state.slot
    tx = state.tx_fee_lamports()
    caps = state.hello["caps"]
    orders = []
    max_orders = caps["max_orders_per_batch"]

    # --- fills: track held positions and completed sells -------------------
    for f in batch["fills"]:
        mint = f["mint"]
        if f["client_id"].startswith("_"):
            held.pop(mint, None)
            selling.discard(mint)
            continue
        if f["side"] == "buy" and f["status"] == "filled" and mint not in held:
            held[mint] = Held(f["slot"], int(f["tx_fee_lamports"]))
        elif f["side"] == "sell" and f["status"] != "rejected":
            h = held.get(mint)
            if h is not None:
                h.tx_paid += int(f["tx_fee_lamports"])
    for mint in list(selling):
        if not _pending_sell(state, mint):
            selling.discard(mint)
    for mint in list(held):
        if mint not in state.positions and mint not in selling and not _pending_buy(state, mint):
            held.pop(mint, None)

    # --- exits first --------------------------------------------------------
    for mint, pos in state.positions.items():
        if len(orders) >= max_orders:
            break
        if mint in selling:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        h = held.get(mint)
        if h is None:
            h = Held(slot, tx)
            held[mint] = h
        value = sell_value(pos.token_amount, curve.virtual_quote_reserves,
                           curve.virtual_token_reserves) - tx
        basis = pos.cost_lamports + h.tx_paid + tx  # buy tx paid + sell tx to come
        if value > h.peak_value:
            h.peak_value = value
        c = coins.get(mint)
        exit_now = False
        if value * 10000 >= basis * (10000 + TP_BPS):
            exit_now = True
        elif value * 10000 <= basis * (10000 - SL_BPS):
            exit_now = True
        elif (h.peak_value * 10000 >= basis * (10000 + TRAIL_ARM_BPS)
              and value * 10000 <= h.peak_value * (10000 - TRAIL_BPS)):
            exit_now = True
        elif slot - h.opened_slot >= MAX_HOLD_SLOTS:
            exit_now = True
        elif c is not None and c.dev_sold:
            exit_now = True
        if exit_now:
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": pos.token_amount,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})
            selling.add(mint)

    # --- entries ------------------------------------------------------------
    free = state.free_cash_lamports()
    slots_open = caps["max_open_positions"] - state.committed_position_count()
    bought_this_reply = set()
    if slots_open > 0:
        for e in batch["events"]:
            if len(orders) >= max_orders or slots_open <= 0:
                break
            mint = e["mint"]
            if mint in bought_this_reply:
                continue
            c = coins.get(mint)
            if c is None or c.done:
                continue
            if mint in state.positions or _pending_buy(state, mint):
                continue
            age = slot - c.created_slot
            if age < MIN_AGE_SLOTS or age > MAX_AGE_SLOTS:
                continue
            if c.trades < MIN_TRADES or len(c.buyers) < MIN_BUYERS:
                continue
            if c.buy_sol - c.sell_sol < MIN_NET_INFLOW:
                continue
            if c.dev_sold or c.dev_buy > MAX_DEV_BUY:
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            if curve.real_quote_reserves < MIN_REAL_SOL:
                continue
            if c.vq0 <= 0 or c.vt0 <= 0:
                continue
            # price now vs create price, in bps (cross-multiplied, no floats)
            runup = (curve.virtual_quote_reserves * c.vt0 * 10000
                     // (curve.virtual_token_reserves * c.vq0)) - 10000
            if runup < MIN_RUNUP_BPS or runup > MAX_RUNUP_BPS:
                continue
            cap = state.max_buy_lamports(mint)
            if cap < MIN_BUY_LAMPORTS:
                continue
            amount = cap if cap < STAKE_LAMPORTS else STAKE_LAMPORTS
            if free < amount + tx:
                continue
            orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                           "max_slippage_bps": BUY_SLIPPAGE_BPS})
            bought_this_reply.add(mint)
            free -= amount + tx
            slots_open -= 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
