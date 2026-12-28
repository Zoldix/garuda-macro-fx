"""Garuda Macro FX - live forex bot for make.fun predicted-forex-week-01.

Strategy (built for annualized MPPM gamma=10 over five forex trading days):
  * Universe: six USD-leg majors on predicted.gg (EUR, GBP, AUD, CAD, CHF, JPY).
  * Signal: hourly EMA(12) vs EMA(48) trend from Kraken's public OHLC API
    (predicted.gg sends no market prices; the starter kit directs entrants to
    this public source). Signal strength is the EMA gap scaled and clipped.
  * Sizing: target notional per pair = strength * 0.9x equity, gross exposure
    capped at 4x equity (far below the 20x margin limit, so a liquidation is
    practically impossible), single orders chunked to at most 0.2x equity
    (under the venue's 25%-of-equity single-order rule).
  * Rebalance band: only trade when target and current notional differ by
    more than 0.15x equity, to limit spread churn in a holiday week.
  * Risk guards: flatten and pause for the rest of the trading day if equity
    falls 1.5% within a day or 3% from the race start.
  * Calendar guards (New York time): flatten before the Wednesday 17:00
    triple overnight-financing cut and reopen after the rollover pause;
    flatten before the New Year close (Dec 31 17:00) and reopen when the
    market returns (Jan 3 17:00); flatten into the final Jan 4 17:00 cut so
    the scored equity is locked in cash.
  * Every race order is tagged client_order_id "mf1.<commit8>.<n>".

Environment (never commit keys):
  CT_API_KEY     predicted.gg agent API key
  RACE_COMMIT8   first 8 hex chars of the submitted commit SHA
  STATE_FILE     optional path for the order counter / equity anchors
  ONCE=1         run one cycle and exit
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
import json
import math
import os
from pathlib import Path
import sys
import time as time_mod
import http.client
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
KEY = os.environ.get("CT_API_KEY", "").strip()
COMMIT8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
STATE_FILE = Path(os.environ.get("STATE_FILE", "bot-state.json"))
NY = ZoneInfo("America/New_York")
UA = "garuda-macro-fx/1.0"

# symbol -> Kraken OHLC pair name
PAIRS = {
    "EUR-USD.KRAKEN": "EURUSD",
    "GBP-USD.KRAKEN": "GBPUSD",
    "AUD-USD.KRAKEN": "AUDUSD",
    "USD-CAD.KRAKEN": "USDCAD",
    "USD-CHF.KRAKEN": "USDCHF",
    "USD-JPY.MASSIVE_FX": "USDJPY",
}
PER_PAIR_CAP = 0.9        # x equity notional at full signal
GROSS_CAP = 4.0           # x equity gross notional
CHUNK = 0.04              # max x equity per single order (small chunks:
                          # same notional, more tagged orders per rebalance)
BAND = 0.10               # rebalance band, x equity
DAY_LOSS_LIMIT = 0.015
TOTAL_LOSS_LIMIT = 0.03
POLL_SEC = int(os.environ.get("POLL_SEC", "300"))


def log(msg: str) -> None:
    print(f"{datetime.now(timezone.utc).isoformat()} {msg}", flush=True)


def http_json(url: str, payload: dict | None = None, auth: bool = False) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    headers = {"Accept": "application/json", "User-Agent": UA,
               "Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = f"Bearer {KEY}"
    req = Request(url, data=data, headers=headers,
                  method="GET" if payload is None else "POST")
    try:
        with urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {exc.code} {url}: {body[:300]}") from exc
    except (URLError, ConnectionError, http.client.HTTPException,
            TimeoutError) as exc:
        # A dropped connection must not kill the cycle: the caller logs the
        # refusal and the next cycle reconciles from live positions. Order
        # client_order_ids are idempotent, so a retry cannot double-fill.
        raise RuntimeError(f"connection error {url}: {exc}") from exc


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:
            pass
    return {"seq": 0, "start_equity": None, "day": None, "day_equity": None,
            "paused_day": None}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=1))


def ema(values: list[float], span: int) -> float:
    k = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def signal_and_price(kraken_pair: str) -> tuple[float, float] | None:
    """Return (strength in [-1,1], last price) from hourly Kraken OHLC."""
    doc = http_json(
        f"https://api.kraken.com/0/public/OHLC?pair={kraken_pair}&interval=60")
    result = doc.get("result") or {}
    candles = next((v for k, v in result.items() if k != "last"), None)
    if not candles or len(candles) < 60:
        return None
    closes = [float(c[4]) for c in candles[-120:]]
    price = closes[-1]
    gap = (ema(closes, 12) - ema(closes, 48)) / price
    # A 0.15% EMA gap is a full-strength trend for a major pair.
    strength = max(-1.0, min(1.0, gap / 0.0015))
    if abs(strength) < 0.15:
        strength = 0.0
    return strength, price


def unit_usd(symbol: str, price: float) -> float:
    base, _, quote = symbol.split(".")[0].partition("-")
    if quote == "USD":
        return price
    if base == "USD":
        return 1.0
    raise RuntimeError(f"no USD leg: {symbol}")


def account() -> tuple[float, dict[str, float]]:
    acct = http_json(f"{API}/v1/account", auth=True)
    equity = float(acct["equity"])
    pos_doc = http_json(f"{API}/v1/positions", auth=True)
    positions: dict[str, float] = {}
    for p in pos_doc.get("items", pos_doc.get("positions", [])):
        if p.get("asset_class") != "fx":
            continue
        mv = p.get("market_value")
        if mv is not None:
            positions[p["symbol"]] = float(mv)
    return equity, positions


def place_order(state: dict, symbol: str, side: str, qty: float) -> bool:
    state["seq"] += 1
    save_state(state)  # never reuse a client_order_id after a crash
    if symbol.endswith(".MASSIVE_FX"):
        qty = math.floor(qty)  # MASSIVE_FX pairs trade in whole units
    cid = f"mf1.{COMMIT8}.{state['seq']}"
    body = {
        "client_order_id": cid,
        "symbol": symbol,
        "asset_class": "fx",
        "side": side,
        "type": "market",
        "time_in_force": "gtc",
        "qty": f"{qty:.2f}",
    }
    try:
        doc = http_json(f"{API}/v1/orders", body, auth=True)
        order = doc.get("order", {})
        log(f"order {cid} {side} {qty:.2f} {symbol} -> "
            f"{order.get('status')} filled={order.get('filled_qty')}")
        return True
    except RuntimeError as exc:
        log(f"order {cid} {side} {qty:.2f} {symbol} REFUSED: {exc}")
        return False


def trade_toward(state: dict, symbol: str, price: float,
                 current_mv: float, target_mv: float, equity: float,
                 force: bool = False) -> None:
    delta = target_mv - current_mv
    if not force and abs(delta) < BAND * equity:
        return
    side = "buy" if delta > 0 else "sell"
    remaining = abs(delta)
    unit = unit_usd(symbol, price)
    while remaining > 0.02 * equity:
        chunk_mv = min(remaining, CHUNK * equity)
        qty = chunk_mv / unit
        if qty < 1:
            break
        if not place_order(state, symbol, side, qty):
            break
        remaining -= chunk_mv
        time_mod.sleep(2)


def flatten(state: dict, positions: dict[str, float],
            prices: dict[str, float], equity: float, why: str) -> None:
    for symbol, mv in positions.items():
        if abs(mv) < 0.01 * equity or symbol not in prices:
            continue
        log(f"flatten {symbol} mv={mv:.0f} ({why})")
        trade_toward(state, symbol, prices[symbol], mv, 0.0, equity, force=True)


def calendar_action(now_ny: datetime) -> str:
    """'trade', 'flat' (stay out), based on the race calendar in NY time."""
    d, t = now_ny.date(), now_ny.time()
    # Daily rollover pause 16:55-17:15 NY: no orders taken.
    if time(16, 50) <= t <= time(17, 20):
        return "flat"
    # Wednesday triple financing: out before 17:00, back after pause.
    if d.weekday() == 2 and t >= time(16, 20):
        return "flat"
    # New Year close: flat from Dec 31 16:00 NY until Jan 3 17:20 NY.
    if (d.month, d.day) == (12, 31) and t >= time(16, 0):
        return "flat"
    if (d.month, d.day) in ((1, 1), (1, 2)):
        return "flat"
    if (d.month, d.day) == (1, 3):
        # Sunday reopening 17:00 NY starts the final (Jan 4) split.
        return "trade" if t >= time(17, 20) else "flat"
    # Final cut Jan 4 17:00 NY: lock in cash from 16:20.
    if (d.month, d.day) == (1, 4) and t >= time(16, 20):
        return "flat"
    if d.weekday() == 5:  # Saturday: market closed all day
        return "flat"
    if d.weekday() == 6 and t < time(17, 20):
        # Sunday: forex reopens 17:00 NY, starting Monday's split.
        return "flat"
    return "trade"


def cycle(state: dict) -> None:
    now_ny = datetime.now(NY)
    equity, positions = account()
    if state["start_equity"] is None:
        state["start_equity"] = equity
    today = now_ny.date().isoformat()
    if state["day"] != today:
        state["day"] = today
        state["day_equity"] = equity
    log(f"equity={equity:.2f} positions={ {k: round(v) for k, v in positions.items()} }")

    prices: dict[str, float] = {}
    strengths: dict[str, float] = {}
    for symbol, pair in PAIRS.items():
        got = signal_and_price(pair)
        if got:
            strengths[symbol], prices[symbol] = got
    log(f"signals={ {k: round(v, 2) for k, v in strengths.items()} }")

    action = calendar_action(now_ny)
    loss_day = 1 - equity / state["day_equity"] if state["day_equity"] else 0
    loss_total = 1 - equity / state["start_equity"]
    if loss_day > DAY_LOSS_LIMIT or loss_total > TOTAL_LOSS_LIMIT:
        state["paused_day"] = today
        action = "flat"
        log(f"risk guard: day_loss={loss_day:.3%} total_loss={loss_total:.3%}")
    if state.get("paused_day") == today:
        action = "flat"

    if action == "flat":
        flatten(state, positions, prices, equity, "calendar/risk guard")
        save_state(state)
        return

    targets = {s: strengths.get(s, 0.0) * PER_PAIR_CAP * equity for s in PAIRS}
    gross = sum(abs(v) for v in targets.values())
    if gross > GROSS_CAP * equity:
        scale = GROSS_CAP * equity / gross
        targets = {s: v * scale for s, v in targets.items()}
    for symbol in PAIRS:
        if symbol in prices:
            trade_toward(state, symbol, prices[symbol],
                         positions.get(symbol, 0.0), targets[symbol], equity)
    save_state(state)


def main() -> int:
    if not KEY or len(COMMIT8) != 8:
        print("CT_API_KEY and RACE_COMMIT8 (8 hex) are required", file=sys.stderr)
        return 2
    state = load_state()
    while True:
        try:
            cycle(state)
        except Exception as exc:  # keep the bot alive across transient errors
            log(f"cycle error: {exc}")
        if os.environ.get("ONCE") == "1":
            return 0
        time_mod.sleep(POLL_SEC)


if __name__ == "__main__":
    raise SystemExit(main())
