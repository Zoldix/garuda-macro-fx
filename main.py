"""Garuda Macro FX sandbox entrypoint (predicted-forex-week-01).

The grading sandbox is offline and holds no secrets, so this program has
exactly one job: prove the bind-by-receipt link between this repository
and the live predicted.gg agent garuda-macro-fx. It reads PREDICTED.json
from the repository root, validates the receipt structure before trusting
it, and writes a canonical copy to the output directory. A malformed or
incomplete receipt fails loudly with a nonzero exit instead of being
copied through, because a silent copy of a broken bind would only fail
later, inside make.fun's intake, with a far less useful error.

The live trading bot is bot.py, run on the entrant's own infrastructure;
nothing this sandbox program prints is scored.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

EXPECTED_HANDLE = "garuda-macro-fx"
REQUIRED_ORDER_FIELDS = ("client_order_id", "id", "status", "symbol")


def load_receipt(path: Path) -> dict:
    """Parse PREDICTED.json and return it, raising ValueError if unusable."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    try:
        receipt = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(receipt, dict):
        raise ValueError(f"{path} must contain a JSON object, got {type(receipt).__name__}")
    return receipt


def validate_receipt(receipt: dict) -> list[str]:
    """Return a list of problems with the receipt; empty means it binds."""
    problems: list[str] = []
    handle = receipt.get("handle")
    if handle != EXPECTED_HANDLE:
        problems.append(f"handle is {handle!r}, expected {EXPECTED_HANDLE!r}")
    order = receipt.get("order")
    if not isinstance(order, dict):
        problems.append("receipt has no 'order' object")
        return problems
    for field in REQUIRED_ORDER_FIELDS:
        if not order.get(field):
            problems.append(f"order.{field} is missing or empty")
    nonce = str(order.get("client_order_id", ""))
    if not nonce.startswith("mf1:"):
        problems.append(f"order.client_order_id {nonce!r} is not an mf1 bind nonce")
    if order.get("status") not in ("accepted", "filled", "partially_filled"):
        problems.append(f"order.status is {order.get('status')!r}, bind not accepted")
    signed = receipt.get("receipt")
    if not isinstance(signed, dict) or not signed:
        problems.append("receipt has no signed 'receipt' object")
    return problems


def main() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    src = bot_dir / "PREDICTED.json"
    try:
        receipt = load_receipt(src)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    problems = validate_receipt(receipt)
    if problems:
        for problem in problems:
            print(f"invalid bind receipt: {problem}", file=sys.stderr)
        return 1
    output_dir.mkdir(parents=True, exist_ok=True)
    dst = output_dir / "PREDICTED.json"
    canonical = json.dumps(receipt, indent=1, sort_keys=True) + "\n"
    try:
        dst.write_text(canonical, encoding="utf-8")
    except OSError as exc:
        print(f"cannot write {dst}: {exc}", file=sys.stderr)
        return 1
    order = receipt["order"]
    print(
        f"bind receipt ok: handle={receipt['handle']} "
        f"order={order['id']} symbol={order['symbol']} status={order['status']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
