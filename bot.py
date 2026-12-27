#!/usr/bin/env python3
"""Nusantara Forecast Desk IV - predicted-predictions-week-01 paper bot.

Strategy in one paragraph: buy liquid Polymarket favourites quoted
0.78-0.975 on the gamma feed, staged in three tranches at least six
hours apart, at most twelve names and $8,000 deployed. Take profit in
two clips (40% early, the rest near certainty or into resolution),
cut any name that falls 12% below entry. Paper only: predicted.gg
simulates every fill, no real money moves, and this bot only ever
trades prediction contracts.

Every race order carries client_order_id mf1.<commit8>.<n> with a
counter persisted in the state file before the order is sent, so a
restart can never reuse a number. Transport is curl subprocesses for
both predicted.gg and the Polymarket gamma API.
"""

import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "https://predicted.gg")
GAMMA = "https://gamma-api.polymarket.com"
CRED_PATH = os.path.expanduser(os.environ.get(
    "PRED_CRED", "~/.config/predicted/predicted-predictions-week-01-v4.json"))
STATE_PATH = os.path.expanduser(os.environ.get(
    "PRED_STATE",
    "~/workspace/makefun/predicted-races/predictions-week-v4-state.json"))
COMMIT8 = os.environ.get("RACE_COMMIT8", "")
CYCLE_SECONDS = int(os.environ.get("PRED_CYCLE", "600"))

ASK_MIN, ASK_MAX = 0.78, 0.975
LONG_DATED_ASK_MAX = 0.85          # contracts ending after Jan 15
MIN_LIQUIDITY = 20000.0
MAX_POSITIONS = 12
DEPLOYED_CAP = 8000.0
TRANCHE_GAP = 6 * 3600
MIN_NOTIONAL = 110.0
NO_BUY_AFTER = "2027-01-02T12:00:00Z"
STOP_AT = "2027-01-03T06:00:00Z"
ROTATE_AFTER = "2026-12-30T00:00:00Z"

CLUSTER_CAPS = {"caribbean": 3, "middle_east": 3}
CLUSTER_WORDS = (
    ("caribbean", ("CUBA", "CUBAN", "VENEZUELA", "MADURO", "HAITI")),
    ("middle_east", ("IRAN", "ISRAEL", "HOUTHI", "YEMEN", "LEBANON",
                     "SYRIA", "GAZA", "HEZBOLLAH")),
    ("ai_models", ("AI_MODEL", "OPENAI", "GOOGLE", "ANTHROPIC", "GEMINI")),
    ("crypto", ("BITCOIN", "BTC", "ETHEREUM", "SOLANA", "CRYPTO")),
    ("fed", ("FED", "INTEREST_RATES", "RATE_CUT", "RATE_HIKE")),
)


def log(message):
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{stamp}] {message}", flush=True)


def parse_ts(text):
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def now_utc():
    return datetime.now(timezone.utc)


def curl_json(url, api_key=None, method="GET", body=None, timeout=60):
    cmd = ["curl", "-s", "--max-time", str(timeout), "-X", method, url]
    if api_key:
        cmd += ["-H", f"Authorization: Bearer {api_key}"]
    if body is not None:
        cmd += ["-H", "Content-Type: application/json", "-d", json.dumps(body)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError(f"curl {method} {url} rc={result.returncode}")
    return json.loads(result.stdout)


class Desk:
    def __init__(self):
        if not re.fullmatch(r"[0-9a-f]{8}", COMMIT8):
            raise SystemExit("RACE_COMMIT8 must be the final commit's 8 hex chars")
        with open(CRED_PATH) as fh:
            cred = json.load(fh)
        self.api_key = cred["api_key"]
        self.handle = cred["handle"]
        self.state = self.load_state()

    # ---------- state ----------
    def load_state(self):
        if os.path.exists(STATE_PATH):
            with open(STATE_PATH) as fh:
                return json.load(fh)
        return {"counter_next": 1, "names": {}, "fills": 0}

    def save_state(self):
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.state, fh, indent=2, sort_keys=True)
        os.replace(tmp, STATE_PATH)

    # ---------- venue reads ----------
    def account(self):
        return curl_json(f"{API}/v1/account", self.api_key)

    def positions(self):
        data = curl_json(f"{API}/v1/positions", self.api_key)
        return [p for p in data.get("items", [])
                if p.get("asset_class") == "prediction"
                and float(p.get("qty", 0)) > 0]

    def instruments(self):
        items, cursor = [], None
        while True:
            url = (f"{API}/v1/instruments?asset_class=prediction"
                   "&resolution_status=open&limit=500")
            if cursor:
                url += f"&cursor={cursor}"
            data = curl_json(url, self.api_key)
            items += data.get("items", [])
            if not data.get("has_more"):
                return items
            cursor = data.get("next_cursor")

    # ---------- gamma quotes ----------
    @staticmethod
    def slug_for(symbol):
        stem = symbol.split(".")[0]
        stem = re.sub(r"_(YES|NO)$", "", stem)
        stem = re.sub(r"_[0-9A-F]{8}$", "", stem)
        return stem.lower().replace("_", "-")

    @classmethod
    def slug_variants(cls, inst):
        """Candidate gamma slugs for one instrument.

        Venue symbols truncate the market slug at 40 chars, so the
        symbol alone misses many markets; the question text usually
        slugifies to the real slug. Try both, plus small rewrites
        ($35,000 -> 35000, U.S. -> us, trailing year dropped). Every
        hit is verified against the question before use, so extra
        candidates are harmless.
        """
        text = unicodedata.normalize("NFKD", inst["name"])
        text = text.encode("ascii", "ignore").decode().lower()
        from_name = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
        variants = {from_name, cls.slug_for(inst["symbol"])}
        variants.add(re.sub(r"(\d)-(\d{3})(?=-|$)", r"\1\2", from_name))
        variants.add(from_name.replace("u-s-", "us-"))
        variants.add(re.sub(r"-20\d\d$", "", from_name))
        return variants

    @staticmethod
    def norm_question(text):
        return re.sub(r"[^a-z0-9]", "", (text or "").lower())

    def quotes(self, instruments):
        """Map symbol -> {ask, bid, liquidity, end} from gamma.

        Gamma quotes the YES token; the NO side is its mirror
        (ask_no = 1 - bid_yes, bid_no = 1 - ask_yes). Markets are
        matched by slug and verified against the instrument name, so
        a wrong slug can never price the wrong contract.
        """
        by_name = {}
        for inst in instruments:
            by_name.setdefault(inst["name"], []).append(inst)
        wanted = set()
        for insts in by_name.values():
            wanted |= self.slug_variants(insts[0])
        markets = {}
        slugs = sorted(wanted)
        for i in range(0, len(slugs), 20):
            chunk = slugs[i:i + 20]
            query = "&".join(f"slug={s}" for s in chunk)
            try:
                found = curl_json(f"{GAMMA}/markets?{query}", timeout=45)
            except Exception as exc:
                log(f"gamma chunk failed: {exc}")
                continue
            if isinstance(found, list):
                for market in found:
                    markets[market.get("slug")] = market
        out = {}
        for name, insts in by_name.items():
            market = None
            for slug in self.slug_variants(insts[0]):
                hit = markets.get(slug)
                if hit and self.norm_question(hit.get("question")) == \
                        self.norm_question(name):
                    market = hit
                    break
            if not market:
                continue
            best_bid = market.get("bestBid")
            best_ask = market.get("bestAsk")
            if best_bid is None or best_ask is None:
                continue
            liquidity = float(market.get("liquidityNum")
                              or market.get("liquidity") or 0)
            for inst in insts:
                if inst["outcome_side"] == "yes":
                    ask, bid = float(best_ask), float(best_bid)
                else:
                    ask, bid = 1.0 - float(best_bid), 1.0 - float(best_ask)
                out[inst["symbol"]] = {
                    "ask": round(ask, 4), "bid": round(bid, 4),
                    "liquidity": liquidity,
                    "end": parse_ts(market.get("endDate")),
                    "name": inst["name"],
                    "event": inst.get("event_id"),
                }
        return out

    # ---------- orders ----------
    def place(self, symbol, side, qty, reason):
        """Send one tagged market order and poll it to a terminal state.

        Intake answers 202/accepted with filled_qty 0; the fill lands
        about a second later, so poll by order id before trusting it.
        The counter is persisted before sending: a crash mid-flight
        leaves a gap, never a reused client_order_id.
        """
        n = self.state["counter_next"]
        self.state["counter_next"] = n + 1
        self.save_state()
        client_id = f"mf1.{COMMIT8}.{n}"
        body = {
            "client_order_id": client_id,
            "symbol": symbol,
            "asset_class": "prediction",
            "side": side,
            "qty": str(int(qty)),
            "type": "market",
            "time_in_force": "gtc",
        }
        answer = curl_json(f"{API}/v1/orders", self.api_key,
                           method="POST", body=body)
        order = answer.get("order", answer)
        order_id = order.get("id")
        deadline = time.time() + 40
        while order.get("status") in ("accepted", "open", "pending",
                                      "partially_filled") \
                and time.time() < deadline:
            time.sleep(2)
            order = curl_json(f"{API}/v1/orders/{order_id}", self.api_key)
            order = order.get("order", order)
        filled = float(order.get("filled_qty") or 0)
        price = order.get("avg_fill_price")
        log(f"order {client_id} {side} {symbol} qty={int(qty)} "
            f"status={order.get('status')} filled={filled:g} "
            f"price={price} ({reason})")
        if filled > 0:
            self.state["fills"] += 1
            self.save_state()
        return order

    # ---------- strategy helpers ----------
    @staticmethod
    def cluster_of(symbol):
        for cluster, words in CLUSTER_WORDS:
            if any(word in symbol for word in words):
                return cluster
        return "other:" + symbol.split("_")[0]

    @staticmethod
    def target_for(ask, deployed):
        if ask >= 0.93:
            target = 800.0
        elif ask >= 0.88:
            target = 650.0
        elif ask >= 0.83:
            target = 500.0
        else:
            target = 400.0
        if deployed > 4500:
            target = min(target, 425.0)
        return target

    def meta(self, symbol):
        return self.state["names"].setdefault(symbol, {
            "tranches": 0, "last_buy": 0, "clipped": False, "topup": False,
        })

    def record_buy(self, symbol, order):
        meta = self.meta(symbol)
        meta["tranches"] += 1
        meta["last_buy"] = int(time.time())
        self.save_state()

    # ---------- exits ----------
    def run_exits(self, positions, quotes):
        now = now_utc()
        for pos in positions:
            symbol = pos["symbol"]
            quote = quotes.get(symbol)
            if not quote:
                continue
            entry = float(pos["avg_cost"])
            held = float(pos["qty"])
            bid = quote["bid"]
            meta = self.meta(symbol)
            hours_left = None
            if quote["end"]:
                hours_left = (quote["end"] - now).total_seconds() / 3600

            sell_all, why = False, ""
            if bid <= entry * 0.88:
                sell_all, why = True, "cut -12%"
            elif bid >= 0.986:
                sell_all, why = True, "near certain 0.986"
            elif bid >= entry * 1.05:
                sell_all, why = True, "+5% take profit"
            elif hours_left is not None and hours_left <= 12 and bid >= 0.965:
                sell_all, why = True, "pre-resolution lock 12h"
            elif hours_left is not None and hours_left <= 36 and bid >= 0.978:
                sell_all, why = True, "pre-resolution lock 36h"
            elif now >= parse_ts(ROTATE_AFTER) and bid >= 0.98:
                sell_all, why = True, "rotate near-certain"

            if sell_all:
                qty = int(held)
                if qty >= 1:
                    self.place(symbol, "sell", qty, why)
                    meta["clipped"] = True
                    self.save_state()
                continue

            if not meta["clipped"] and held >= 25 and (
                    bid >= entry * 1.02
                    or (bid >= 0.97 and bid >= entry * 1.005)):
                qty = max(5, int(held * 0.4))
                order = self.place(symbol, "sell", qty, "first clip 40%")
                if float(order.get("filled_qty") or 0) > 0:
                    meta["clipped"] = True
                    self.save_state()

    # ---------- entries ----------
    def run_entries(self, positions, quotes):
        now = now_utc()
        if now >= parse_ts(NO_BUY_AFTER):
            return
        held = {p["symbol"]: p for p in positions}
        deployed = sum(float(p["cost_basis"]) for p in positions)
        cluster_count = {}
        for symbol in held:
            cluster = self.cluster_of(symbol)
            cluster_count[cluster] = cluster_count.get(cluster, 0) + 1

        # Scale-ins first: deepen names we already own before opening
        # new ones, one tranche per name per cycle.
        for symbol, pos in held.items():
            quote = quotes.get(symbol)
            if not quote:
                continue
            meta = self.meta(symbol)
            if meta["clipped"]:
                continue
            entry = float(pos["avg_cost"])
            ask = quote["ask"]
            if not (entry - 0.08 <= ask <= entry + 0.025):
                continue
            if quote["end"] and (quote["end"] - now).total_seconds() < 36 * 3600:
                continue
            if time.time() - meta["last_buy"] < TRANCHE_GAP:
                continue
            target = self.target_for(ask, deployed)
            cost = float(pos["cost_basis"])
            if meta["tranches"] < 3:
                notional = min(target / 3, target - cost)
                reason = f"tranche {meta['tranches'] + 1}/3"
            elif not meta["topup"] and cost < target * 0.9:
                notional = min(target - cost, 250.0)
                reason = "capital-recycle top-up"
            else:
                continue
            if notional < MIN_NOTIONAL or deployed + notional > DEPLOYED_CAP:
                continue
            qty = int(notional / ask)
            order = self.place(symbol, "buy", qty, reason)
            if float(order.get("filled_qty") or 0) > 0:
                if meta["tranches"] >= 3:
                    meta["topup"] = True
                self.record_buy(symbol, order)
                deployed += qty * ask

        # New names: liquid favourites, best liquidity first.
        candidates = []
        for symbol, quote in quotes.items():
            if symbol in held:
                continue
            ask = quote["ask"]
            if not (ASK_MIN <= ask <= ASK_MAX):
                continue
            if quote["liquidity"] < MIN_LIQUIDITY:
                continue
            if quote["end"]:
                if quote["end"] <= now:
                    continue
                if quote["end"] > parse_ts("2027-01-15T00:00:00Z") \
                        and ask > LONG_DATED_ASK_MAX:
                    continue
            candidates.append((symbol, quote))
        candidates.sort(key=lambda item: -item[1]["liquidity"])

        held_events = {p.get("event_id") for p in positions}
        for symbol, quote in candidates:
            if len(held) >= MAX_POSITIONS:
                break
            # One name per event: two sides of the same question (or
            # two outcomes of one contest) win and lose together.
            if quote.get("event") and quote["event"] in held_events:
                continue
            cluster = self.cluster_of(symbol)
            if cluster_count.get(cluster, 0) >= CLUSTER_CAPS.get(cluster, 2):
                continue
            target = self.target_for(quote["ask"], deployed)
            notional = max(MIN_NOTIONAL, target / 3)
            if deployed + notional > DEPLOYED_CAP:
                continue
            qty = int(notional / quote["ask"])
            order = self.place(symbol, "buy", qty,
                               f"open tranche 1/3 ask={quote['ask']}")
            if float(order.get("filled_qty") or 0) > 0:
                self.record_buy(symbol, order)
                held[symbol] = {"symbol": symbol}
                held_events.add(quote.get("event"))
                cluster_count[cluster] = cluster_count.get(cluster, 0) + 1
                deployed += qty * quote["ask"]

    # ---------- main loop ----------
    def cycle(self):
        account = self.account()
        positions = self.positions()
        instruments = self.instruments()
        quotes = self.quotes(instruments)
        deployed = sum(float(p["cost_basis"]) for p in positions)
        log(f"equity={account.get('equity')} cash={account.get('cash')} "
            f"positions={len(positions)} deployed={deployed:.0f} "
            f"universe={len(instruments)} quoted={len(quotes)} "
            f"counter_next={self.state['counter_next']}")
        self.run_exits(positions, quotes)
        positions = self.positions()
        self.run_entries(positions, quotes)

    def run(self):
        log(f"start handle={self.handle} commit8={COMMIT8} state={STATE_PATH}")
        while now_utc() < parse_ts(STOP_AT):
            try:
                self.cycle()
            except Exception as exc:
                log(f"cycle error: {exc!r}")
            time.sleep(CYCLE_SECONDS)
        log("stop time reached, exiting")


if __name__ == "__main__":
    Desk().run()
