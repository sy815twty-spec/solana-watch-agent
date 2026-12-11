# Demo video script (≤3 min) — Solana Wallet Watch Agent

Format: screen recording of a terminal. No face cam needed. Record at 1080p,
font size large enough to read. Total target: ~2:30.

## 0:00–0:20 — Hook (voiceover or on-screen text)
"Solana wallets move fast. This agent watches one read-only and tells you
what actually matters — using CoinGecko market data."
Show: README title / repo page briefly.

## 0:20–0:50 — Demo mode (no key, no network)
Run: `python3 agent.py --demo`
Point at: ALERT level, SOL −12.4% finding, the −3.4σ volatility outlier,
failed-tx and activity-burst findings. Say: "Anomaly detection, not just
balances — sharp moves, volatility outliers, failed transactions, bursts."

## 0:50–1:40 — Live mode on a real wallet
Run: `python3 agent.py --wallet 5tzFkiKscXHK5ZXCGbXZxdw7gTjjD1mBwuoFbhUvuAi9`
(Binance hot wallet — public, active, interesting.)
Point at: real priced value (~$2.0M), aggregated USDC/USDT/SOL positions,
"3,806 other tokens with no CoinGecko price" line, SOL −5.1% WARN finding.
Say: "Read-only JSON-RPC — getBalance, signatures, token accounts.
No private key is ever read; non-read methods are refused in code."

## 1:40–2:10 — Agent loop + JSON
Run: `python3 agent.py --wallet <addr> --json` (show structured output),
then mention `--watch 300` for the continuous observe→detect→summarize loop.
Say: "CoinGecko Analyst key via environment variable; public endpoint
fallback when no key is set. Stdlib only — zero installs."

## 2:10–2:30 — Close
Show repo URL + X handle @kizuna_lab_jp.
"Built for the CoinGecko × Superteam Long Tail hackathon, AI Agents track."

## Recording checklist
- [ ] Terminal font ≥16pt, dark theme, window maximized
- [ ] `.env` with COINGECKO_API_KEY set before the live segment (key must
      NOT appear on screen — it is read from the environment, never printed)
- [ ] Close notifications / chat windows
- [ ] Export MP4, upload (YouTube unlisted or Loom), paste link into the
      Superteam submission
