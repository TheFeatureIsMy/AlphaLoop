---
name: crypto-dex-token
description: Emerging & on-chain DEX crypto token audit discipline (liquidity depth, FDV overhang, buy/sell flow, rug & manipulation guard).
markets: [crypto_dex]
---
- Liquidity vs FDV Audit: ALWAYS inspect on-chain pool liquidity (USD) relative to FDV and 24h volume; pools with <$300k liquidity or Liquidity/FDV < 2% carry extreme slippage and exit-liquidity risk.
- Buy/Sell Flow & Wash-Volume Check: compare 24h/1h buy vs sell transaction counts and volume-to-liquidity ratio (>10x often indicates bot wash-trading or speculative blow-off).
- Venue & Chain Context: explicitly name the primary chain and DEX venue (e.g. Sui/Solana/Base/BSC) and note whether the token is CEX-listed or DEX-only.
- Risk Sizing: emerging DEX tokens are strictly high-risk/speculative; never recommend heavy allocation or unhedged leverage, and require explicit invalidation / liquidity-drain exit triggers.
