# Solana Wallet Watch Agent

A read-only AI agent for the CoinGecko "Long Tail" API Hackathon
(**AI Agents with CoinGecko Data** track). It watches a Solana wallet,
enriches every position with CoinGecko market data, and explains what is
abnormal — in one short brief instead of raw explorer pages.

**Safety by construction:** the agent only ever calls Solana `get*` RPC
methods and only needs a *public* wallet address. No private key, no signing,
no transactions.

▶ **Demo video (101s):** https://www.youtube.com/watch?v=HayybdSlixo

**Live-verified 2026-12-11:** pointed at a large public exchange hot wallet,
the agent priced **$2,011,060.73** of positions (USDC ≈ $1.98M, USDT ≈ $23k,
SOL 66.36) and returned a **WARN** brief flagging SOL's −5.1% 24h move —
3,806 unpriced tokens summarised by count, never silently dropped.

## What it detects

- **Sharp moves** — any priced position moving ≥5% in 24h (configurable),
  escalated at ≥10%.
- **Volatility outliers** — the latest hourly SOL return scored as a z-score
  against the trailing 7 days of CoinGecko chart data; ≥2.5σ is flagged,
  ≥4σ is an alert. This separates "SOL is drifting" from "something just happened".
- **Wallet activity** — failed transactions and activity bursts
  (≥10 transactions/hour) from `getSignaturesForAddress`.
- **Balance changes** vs. the previous run (state kept in `.state.json`).
- **Unpriced tokens** are listed explicitly, never silently dropped.

## Run it

Zero installs — Python 3.10+ standard library only.

```bash
# Demo: fixture data, no API key, no network (used in the demo video)
python3 agent.py --demo

# Live: any public Solana address
WALLET_ADDRESS=<address> python3 agent.py

# Live with a CoinGecko Analyst/Pro key (higher limits, pro endpoint)
COINGECKO_API_KEY=<key> WALLET_ADDRESS=<address> python3 agent.py

# Agent loop: re-check every 5 minutes, JSON for piping into other tools
WALLET_ADDRESS=<address> python3 agent.py --watch 300 --json
```

Without a key it falls back to CoinGecko's public endpoint, so it still runs;
the Analyst key mainly buys rate-limit headroom for the `--watch` loop.

## Example (demo mode)

```
Solana Wallet Watch — 2026-12-11T03:57:00+00:00
Wallet DemoWa11…1111  ·  priced value $2,454.02  ·  level: ALERT

  SOL         12.4831 × $     57.84 = $    722.02   24h -12.4%
  USDC       850.0000 × $      1.00 = $    850.00   24h +0.0%
  JUP       4200.0000 × $      0.21 = $    882.00   24h +6.4%
  Unknown… 99999.0000   (no CoinGecko price)

Findings:
  [!] SOL moved -12.4% in 24h ($57.84); position worth $722.02.
  [!] JUP moved +6.4% in 24h ($0.21); position worth $882.00.
  [!] SOL hourly return is a -3.4σ outlier vs. the last 7 days …
  [!] 1 of the last 14 transactions failed on-chain.
  [!] Activity burst: 14 transactions in the last hour.
  [·] SOL balance changed +0.4831 SOL since the last check.
```

## How it works

```
Solana JSON-RPC (read-only)          CoinGecko API
  getBalance                           simple/price (price, 24h Δ, volume)
  getSignaturesForAddress     ──┐      coins/solana/market_chart (7d hourly)
  getTokenAccountsByOwner       │
                                ▼
                    analyze(): holdings valuation,
                    anomaly rules, alert level
                                │
                                ▼
                    brief (text) / JSON / watch loop
```

Known SPL mints (USDC, USDT, mSOL, JUP, BONK) are mapped to CoinGecko IDs in
`KNOWN_MINTS`; extending coverage is a one-line change per token.

## Tests

```bash
python3 -m pytest tests/ -q     # or: python3 -m unittest discover tests
```

## Roadmap

- Price every SPL token via CoinGecko's on-chain token endpoints instead of a
  curated mint map.
- Optional LLM-written narrative on top of the deterministic findings
  (findings stay rule-based so alerts are auditable).
- Telegram/Discord delivery from the `--watch` loop.
