#!/usr/bin/env python3
"""Solana Wallet Watch Agent — CoinGecko "Long Tail" Hackathon (AI Agents track).

Read-only agent loop: observe -> detect -> summarize -> alert.
  * Observes a Solana wallet via JSON-RPC (balance, recent signatures, SPL tokens).
    No private key is ever read; the wallet address is the only input.
  * Enriches holdings with CoinGecko market data (price, 24h change, 7d chart).
  * Detects anomalies: sharp 24h / hourly moves, volatility spikes (z-score),
    failed transactions, bursts of activity, balance changes vs. last run.
  * Emits a short human-readable brief (and optional JSON) with an alert level.

Stdlib only — `python3 agent.py --demo` works with zero installs and no API key.
Live mode uses COINGECKO_API_KEY when set (Analyst/Pro or Demo key) and falls
back to CoinGecko's public endpoint when it is not.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

LAMPORTS_PER_SOL = 1_000_000_000
STATE_PATH = Path(__file__).with_name(".state.json")

# SPL mint -> CoinGecko id for the tokens a typical wallet holds.
KNOWN_MINTS = {
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": ("usd-coin", "USDC"),
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": ("tether", "USDT"),
    "mSoLzYCxHdYgdzU16g5QSh3i5K3z3KZK7ytfqcJm7So": ("msol", "mSOL"),
    "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN": ("jupiter-exchange-solana", "JUP"),
    "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263": ("bonk", "BONK"),
}


# --------------------------------------------------------------------------- HTTP
def _build_opener() -> urllib.request.OpenerDirector:
    """Opener honoring HTTP(S)_PROXY env vars, including proxy credentials."""
    proxy = next((os.environ[k] for k in
                  ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")
                  if os.environ.get(k)), None)
    if not proxy:
        return urllib.request.build_opener()
    from urllib.parse import unquote, urlsplit
    u = urlsplit(proxy)
    handlers: list = [urllib.request.ProxyHandler({"http": proxy, "https": proxy})]
    if u.username:
        mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        mgr.add_password(None, f"{u.scheme}://{u.hostname}:{u.port}",
                         unquote(u.username), unquote(u.password or ""))
        handlers.append(urllib.request.ProxyBasicAuthHandler(mgr))
    return urllib.request.build_opener(*handlers)


_OPENER = _build_opener()


def http_json(url: str, *, headers: dict | None = None, payload: dict | None = None,
              timeout: float = 20.0) -> dict:
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={
        "Accept": "application/json",
        "User-Agent": "solana-watch-agent/0.1 (hackathon)",
        **({"Content-Type": "application/json"} if data else {}),
        **(headers or {}),
    })
    with _OPENER.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


# --------------------------------------------------------------------- CoinGecko
class CoinGecko:
    """Price + chart client. Key optional; header depends on plan."""

    def __init__(self, api_key: str | None = None, plan: str = "pro"):
        self.api_key, self.plan = api_key, plan
        self.base = ("https://pro-api.coingecko.com/api/v3" if api_key and plan == "pro"
                     else "https://api.coingecko.com/api/v3")

    def _headers(self) -> dict:
        if not self.api_key:
            return {}
        name = "x-cg-pro-api-key" if self.plan == "pro" else "x-cg-demo-api-key"
        return {name: self.api_key}

    def prices(self, ids: list[str]) -> dict:
        q = ",".join(sorted(set(ids)))
        return http_json(
            f"{self.base}/simple/price?ids={q}&vs_currencies=usd"
            "&include_24hr_change=true&include_24hr_vol=true",
            headers=self._headers())

    def hourly_closes(self, coin_id: str, days: int = 7) -> list[float]:
        raw = http_json(
            f"{self.base}/coins/{coin_id}/market_chart?vs_currency=usd&days={days}",
            headers=self._headers())
        return [p[1] for p in raw.get("prices", [])]


# ------------------------------------------------------------------------ Solana
class SolanaRPC:
    """Read-only JSON-RPC. Only get* methods are used, by construction."""

    def __init__(self, url: str = "https://api.mainnet-beta.solana.com"):
        self.url = url

    def call(self, method: str, params: list) -> object:
        assert method.startswith("get"), f"read-only agent refuses {method}"
        out = http_json(self.url, payload={
            "jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        if "error" in out:
            raise RuntimeError(f"Solana RPC {method}: {out['error']}")
        return out["result"]

    def snapshot(self, wallet: str, sig_limit: int = 20) -> dict:
        lamports = self.call("getBalance", [wallet])["value"]
        sigs = self.call("getSignaturesForAddress", [wallet, {"limit": sig_limit}])
        token_accounts = self.call("getTokenAccountsByOwner", [
            wallet,
            {"programId": "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"},
            {"encoding": "jsonParsed"},
        ])["value"]
        tokens = []
        for acct in token_accounts:
            info = acct["account"]["data"]["parsed"]["info"]
            amount = info["tokenAmount"]["uiAmount"] or 0
            if amount > 0:
                tokens.append({"mint": info["mint"], "amount": amount})
        return {"wallet": wallet, "sol": lamports / LAMPORTS_PER_SOL,
                "signatures": sigs, "tokens": tokens}


# ---------------------------------------------------------------------- analysis
@dataclass
class Finding:
    level: str          # info | warn | alert
    text: str


@dataclass
class Report:
    wallet: str
    generated_at: str
    total_usd: float
    holdings: list[dict] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    @property
    def alert_level(self) -> str:
        order = {"info": 0, "warn": 1, "alert": 2}
        return max((f.level for f in self.findings),
                   key=lambda lv: order[lv], default="info")


def volatility_zscore(closes: list[float]) -> float | None:
    """Z-score of the latest hourly return vs. the trailing distribution."""
    if len(closes) < 30:
        return None
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]
    if len(rets) < 30 or statistics.pstdev(rets[:-1]) == 0:
        return None
    return (rets[-1] - statistics.mean(rets[:-1])) / statistics.pstdev(rets[:-1])


def analyze(snap: dict, prices: dict, sol_closes: list[float],
            prev_state: dict | None, *, move_24h_pct: float = 5.0,
            z_alert: float = 2.5) -> Report:
    report = Report(
        wallet=snap["wallet"],
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        total_usd=0.0)

    # Holdings: SOL first, then priced SPL tokens; unpriced mints are listed, not hidden.
    positions = [("solana", "SOL", snap["sol"])]
    for tok in snap["tokens"]:
        cg_id, symbol = KNOWN_MINTS.get(tok["mint"], (None, tok["mint"][:6] + "…"))
        positions.append((cg_id, symbol, tok["amount"]))

    for cg_id, symbol, amount in positions:
        quote = prices.get(cg_id or "", {})
        price = quote.get("usd")
        value = amount * price if price else None
        if value:
            report.total_usd += value
        report.holdings.append({
            "symbol": symbol, "amount": amount, "price_usd": price,
            "value_usd": value, "change_24h_pct": quote.get("usd_24h_change")})
        change = quote.get("usd_24h_change")
        if change is not None and abs(change) >= move_24h_pct and (value or 0) >= 1:
            report.findings.append(Finding(
                "alert" if abs(change) >= 2 * move_24h_pct else "warn",
                f"{symbol} moved {change:+.1f}% in 24h "
                f"(${price:,.2f}); position worth ${value:,.2f}."))

    z = volatility_zscore(sol_closes)
    if z is not None and abs(z) >= z_alert:
        report.findings.append(Finding(
            "alert" if abs(z) >= 4 else "warn",
            f"SOL hourly return is a {z:+.1f}σ outlier vs. the last 7 days "
            "— abnormal volatility, not routine drift."))

    sigs = snap["signatures"]
    failed = [s for s in sigs if s.get("err")]
    if failed:
        report.findings.append(Finding(
            "warn", f"{len(failed)} of the last {len(sigs)} transactions failed on-chain."))
    now = time.time()
    recent = [s for s in sigs if s.get("blockTime") and now - s["blockTime"] < 3600]
    if len(recent) >= 10:
        report.findings.append(Finding(
            "warn", f"Activity burst: {len(recent)} transactions in the last hour."))

    if prev_state and prev_state.get("wallet") == snap["wallet"]:
        delta = snap["sol"] - prev_state.get("sol", snap["sol"])
        if abs(delta) >= 0.01:
            report.findings.append(Finding(
                "info", f"SOL balance changed {delta:+.4f} SOL since the last check."))
    if not report.findings:
        report.findings.append(Finding("info", "No anomalies detected."))
    return report


def render(report: Report) -> str:
    lines = [
        f"Solana Wallet Watch — {report.generated_at}",
        f"Wallet {report.wallet[:8]}…{report.wallet[-4:]}  ·  "
        f"priced value ${report.total_usd:,.2f}  ·  level: {report.alert_level.upper()}",
        "",
    ]
    # Aggregate token accounts by symbol (hot wallets hold many dust accounts
    # of the same mint) and show the top positions; the rest is summarized.
    by_symbol: dict[str, dict] = {}
    for h in report.holdings:
        if h["price_usd"] is None:
            continue
        agg = by_symbol.setdefault(h["symbol"], {**h, "amount": 0.0, "value_usd": 0.0})
        agg["amount"] += h["amount"]
        agg["value_usd"] += h["value_usd"]
    priced = sorted(by_symbol.values(), key=lambda h: h["value_usd"], reverse=True)
    unpriced = [h for h in report.holdings if h["price_usd"] is None]
    for h in priced[:10]:
        chg = h["change_24h_pct"]
        lines.append(
            f"  {h['symbol']:<8} {h['amount']:>14,.4f} × ${h['price_usd']:>10,.2f}"
            f" = ${h['value_usd']:>10,.2f}"
            + (f"   24h {chg:+.1f}%" if chg is not None else ""))
    if len(priced) > 10:
        rest = priced[10:]
        lines.append(f"  …and {len(rest)} more priced token(s) "
                     f"worth ${sum(h['value_usd'] for h in rest):,.2f}")
    if unpriced:
        lines.append(f"  …and {len(unpriced)} other token(s) with no CoinGecko price")
    lines += ["", "Findings:"]
    icon = {"info": "·", "warn": "!", "alert": "!!"}
    lines += [f"  [{icon[f.level]}] {f.text}" for f in report.findings]
    return "\n".join(lines)


# -------------------------------------------------------------------------- demo
def demo_inputs() -> tuple[dict, dict, list[float], dict]:
    """Fixture data so the demo video needs no key, wallet, or network."""
    now = int(time.time())
    snap = {
        "wallet": "DemoWa11et1111111111111111111111111111111",
        "sol": 12.4831,
        "tokens": [
            {"mint": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "amount": 850.0},
            {"mint": "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN", "amount": 4200.0},
            {"mint": "UnknownMint1111111111111111111111111111111", "amount": 99999.0},
        ],
        "signatures": [
            {"signature": f"demo{i}", "err": ({"InstructionError": [0, "Custom"]}
                                             if i == 3 else None),
             "blockTime": now - i * 240}
            for i in range(14)],
    }
    prices = {
        "solana": {"usd": 57.84, "usd_24h_change": -12.4},
        "usd-coin": {"usd": 1.0, "usd_24h_change": 0.01},
        "jupiter-exchange-solana": {"usd": 0.21, "usd_24h_change": 6.4},
    }
    closes, price = [], 64.0
    for i in range(168):                      # 7 days hourly, calm then a drop
        price *= 1 + 0.011 * math.sin(i * 1.7) + 0.006 * math.cos(i * 0.43)
        closes.append(price)
    closes[-1] = closes[-2] * 0.97            # -3% final hour -> z-score outlier
    return snap, prices, closes, {"wallet": snap["wallet"], "sol": 12.0}


# --------------------------------------------------------------------------- CLI
def run_once(args) -> Report:
    if args.demo:
        snap, prices, closes, prev = demo_inputs()
        return analyze(snap, prices, closes, prev,
                       move_24h_pct=args.move_24h, z_alert=args.z_alert)

    wallet = args.wallet or os.environ.get("WALLET_ADDRESS")
    if not wallet:
        sys.exit("Set WALLET_ADDRESS or pass --wallet (public address only).")
    cg = CoinGecko(os.environ.get("COINGECKO_API_KEY"),
                   os.environ.get("COINGECKO_PLAN", "pro"))
    snap = SolanaRPC(os.environ.get(
        "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")).snapshot(wallet)
    ids = ["solana"] + [KNOWN_MINTS[t["mint"]][0] for t in snap["tokens"]
                        if t["mint"] in KNOWN_MINTS]
    prev = json.loads(STATE_PATH.read_text()) if STATE_PATH.exists() else None
    report = analyze(snap, cg.prices(ids), cg.hourly_closes("solana"), prev,
                     move_24h_pct=args.move_24h, z_alert=args.z_alert)
    STATE_PATH.write_text(json.dumps(
        {"wallet": wallet, "sol": snap["sol"], "checked_at": report.generated_at}))
    return report


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--wallet", help="Solana public address (or WALLET_ADDRESS)")
    p.add_argument("--demo", action="store_true", help="fixture data, no network/key")
    p.add_argument("--json", action="store_true", help="emit JSON instead of text")
    p.add_argument("--watch", type=int, metavar="SECONDS",
                   help="repeat the agent loop every N seconds")
    p.add_argument("--move-24h", type=float, default=5.0,
                   help="24h move %% that counts as an anomaly (default 5)")
    p.add_argument("--z-alert", type=float, default=2.5,
                   help="hourly-return z-score threshold (default 2.5)")
    args = p.parse_args()

    while True:
        try:
            report = run_once(args)
        except (urllib.error.URLError, RuntimeError) as exc:
            print(f"check failed: {exc}", file=sys.stderr)
            if not args.watch:
                raise SystemExit(1)
        else:
            if args.json:
                print(json.dumps({
                    "wallet": report.wallet, "generated_at": report.generated_at,
                    "total_usd": round(report.total_usd, 2),
                    "alert_level": report.alert_level,
                    "holdings": report.holdings,
                    "findings": [vars(f) for f in report.findings]}, indent=2))
            else:
                print(render(report))
        if not args.watch:
            break
        time.sleep(args.watch)
        print("\n---\n")


if __name__ == "__main__":
    main()
