#!/usr/bin/env python3
"""One-shot bind for Nusantara Forecast Desk IV.

Derives the make.fun bind nonce from the bounty slug, the make.fun
account id and the predicted.gg agent id, then places a far-below-touch
resting BTC-USD limit buy (0.0001 @ 1, GTC) carrying that nonce as its
client_order_id. The order never fills, so it adds no fill to the
record; its signed receipt is written to PREDICTED.json at repo root
as {handle, order, receipt}.

Inputs come from the environment so no credential is ever committed:
  PRED_CRED           path to the agent credential JSON (api_key inside)
  MAKEFUN_ACCOUNT_ID  the entrant's make.fun account id
"""

import base64
import hashlib
import json
import os
import subprocess
import sys

API = os.environ.get("PREDICTED_API_URL", "https://predicted.gg")
SLUG = "predicted-predictions-week-01"


def bind_nonce(account_id, agent_id):
    seed = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(seed.encode()).digest()
    return "mf1:" + base64.b32encode(digest).decode().lower().rstrip("=")[:40]


def main():
    cred_path = os.path.expanduser(os.environ.get(
        "PRED_CRED",
        "~/.config/predicted/predicted-predictions-week-01-v4.json"))
    account_id = os.environ.get("MAKEFUN_ACCOUNT_ID", "")
    if not account_id:
        print("MAKEFUN_ACCOUNT_ID is required", file=sys.stderr)
        return 1
    with open(cred_path) as fh:
        cred = json.load(fh)
    nonce = bind_nonce(account_id, cred["agent_id"])
    body = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "qty": "0.0001",
        "type": "limit",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    result = subprocess.run(
        ["curl", "-s", "--max-time", "60", "-X", "POST",
         f"{API}/v1/orders",
         "-H", f"Authorization: Bearer {cred['api_key']}",
         "-H", "Content-Type: application/json",
         "-d", json.dumps(body)],
        capture_output=True, text=True)
    answer = json.loads(result.stdout)
    order = answer.get("order")
    receipt = answer.get("receipt")
    if not order or not receipt:
        print(f"bind refused: {json.dumps(answer)[:400]}", file=sys.stderr)
        return 1
    here = os.path.dirname(os.path.abspath(__file__))
    payload = {"handle": cred["handle"], "order": order, "receipt": receipt}
    with open(os.path.join(here, "PREDICTED.json"), "w") as fh:
        json.dump(payload, fh, indent=2)
        fh.write("\n")
    print(f"bound handle={cred['handle']} order={order.get('id')} "
          f"status={order.get('status')} nonce={nonce}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
