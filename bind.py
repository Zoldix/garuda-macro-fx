"""Bind-by-receipt for predicted-forex-week-01.

Places one far-below-touch resting BTC-USD limit buy (qty 0.0001 at $1, GTC)
carrying the deterministic mf1:<base32> nonce, and writes PREDICTED.json with
the handle, the order, and the signed predicted.gg receipt. The order never
fills, so it adds no fill and no out-of-class activity.

Environment: CT_API_KEY, MAKEFUN_ACCOUNT_ID, AGENT_ID, AGENT_HANDLE.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SLUG = "predicted-forex-week-01"
API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def nonce(account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode()).digest()
    return "mf1:" + base64.b32encode(digest).decode().lower().rstrip("=")[:40]


def main() -> int:
    key = os.environ["CT_API_KEY"]
    body = {
        "client_order_id": nonce(os.environ["MAKEFUN_ACCOUNT_ID"],
                                 os.environ["AGENT_ID"]),
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "time_in_force": "gtc",
        "qty": "0.0001",
        "limit_price": "1",
    }
    req = Request(f"{API}/v1/orders", data=json.dumps(body).encode(),
                  method="POST",
                  headers={"Content-Type": "application/json",
                           "User-Agent": "garuda-macro-fx/1.0",
                           "Authorization": f"Bearer {key}"})
    try:
        with urlopen(req, timeout=30) as resp:
            doc = json.loads(resp.read().decode())
    except HTTPError as exc:
        print(exc.read().decode("utf-8", "replace")[:500], file=sys.stderr)
        return 1
    out = {"handle": os.environ["AGENT_HANDLE"],
           "order": doc.get("order", {}), "receipt": doc.get("receipt", {})}
    Path("PREDICTED.json").write_text(json.dumps(out, indent=1))
    print(f"bound handle={out['handle']} order={out['order'].get('id')} "
          f"status={out['order'].get('status')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
