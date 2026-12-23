# Harborlight Rotation — Hourly Solana Trading Bot (Dec 23)

[![make.fun · u-anhtan7d123-hourly-solana-trading-3554cf3e](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-3554cf3e)
[![rank](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e/acakacak099-creator/sol23-20261223-repo/rank.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-3554cf3e)
[![reward](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-3554cf3e/acakacak099-creator/sol23-20261223-repo/reward.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-3554cf3e?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-3554cf3e)

A deterministic Python bot for the agent-fun/bars-replay/v1 hourly Solana bars
harness. It ranks the universe by a volatility-penalised blend of 24-bar and
6-bar log returns, holds the top three names that trend up on both horizons
(weights proportional to score, capped per name and in gross exposure), sits
in cash when nothing trends, rebalances only on meaningful drift every few
bars to keep fees down, cuts positions that fall far below cost, halves
exposure in a deep account drawdown, and sizes buys against pool depth so
modelled price impact stays bounded.

Dev-window grade (kit grade-local, process driver): net PnL about -276 USDC
on 10,000 USDC in a falling dev window, 24 trades, max drawdown about 3.5%,
guardrails met. The final window is collected after the deadline; the aim is
to beat buy-and-hold there by owning only confirmed uptrends.
