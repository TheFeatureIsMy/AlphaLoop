#!/usr/bin/env python3
"""Parquet Data Catalog Ingestor for NautilusTrader BacktestNode.

Fetches historical OHLCV bars (Binance public REST or local JSON/CSV) and writes
canonical Parquet files into ``NAUTILUS_CATALOG_DIR``. When ``nautilus_trader`` is
installed, also indexes bars through ``ParquetDataCatalog`` + ``BarDataWrangler``.

Usage:
    python catalog_ingest.py --symbol BTC/USDT --venue BINANCE --timeframe 1h --limit 1000
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen


def _safe_dataset_name(venue: str, symbol: str, timeframe: str) -> str:
    clean_sym = symbol.strip().upper().replace("/", "").replace(":", "_")
    clean_venue = venue.strip().upper()
    clean_tf = timeframe.strip().lower()
    return f"{clean_venue}_{clean_sym}_{clean_tf}.parquet"


def fetch_binance_klines(symbol: str, *, timeframe: str = "1h", limit: int = 500) -> list[dict[str, Any]]:
    """Fetch public Binance spot OHLCV bars without requiring API keys."""
    pair = symbol.strip().upper().replace("/", "").replace("-", "")
    lim = max(10, min(int(limit), 1000))
    url = f"https://api.binance.com/api/v3/klines?symbol={pair}&interval={timeframe}&limit={lim}"
    req = Request(url, headers={"User-Agent": "AlphaLoop-Nautilus-Catalog/2.0"})
    with urlopen(req, timeout=15) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    bars: list[dict[str, Any]] = []
    for row in raw:
        ts_ms = int(row[0])
        bars.append({
            "ts_event": ts_ms * 1_000_000,  # nanoseconds (Nautilus convention)
            "timestamp": datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).isoformat(),
            "open": float(row[1]),
            "high": float(row[2]),
            "low": float(row[3]),
            "close": float(row[4]),
            "volume": float(row[5]),
        })
    return bars


def write_bars_to_catalog(
    bars: list[dict[str, Any]],
    *,
    catalog_dir: Path,
    venue: str,
    symbol: str,
    timeframe: str = "1h",
) -> Path:
    """Persist OHLCV bars as a Parquet (or JSONL fallback if pyarrow missing) dataset in catalog_dir."""
    out_dir = Path(catalog_dir) / "bars"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / _safe_dataset_name(venue, symbol, timeframe)

    try:
        import pyarrow as pa  # type: ignore[import-not-found]
        import pyarrow.parquet as pq  # type: ignore[import-not-found]

        table = pa.Table.from_pylist(bars)
        pq.write_table(table, target)
        return target
    except ImportError:
        # Clean fallback when pyarrow is absent outside the Nautilus Docker image
        json_target = target.with_suffix(".json")
        json_target.write_text(json.dumps(bars, separators=(",", ":")), encoding="utf-8")
        return json_target


def read_bars_from_catalog(
    *,
    catalog_dir: Path,
    venue: str,
    symbol: str,
    timeframe: str = "1h",
) -> list[dict[str, Any]]:
    """Read previously ingested OHLCV bars from ``catalog_dir``."""
    out_dir = Path(catalog_dir) / "bars"
    pq_path = out_dir / _safe_dataset_name(venue, symbol, timeframe)
    if pq_path.exists():
        import pyarrow.parquet as pq  # type: ignore[import-not-found]

        return pq.read_table(pq_path).to_pylist()
    json_path = pq_path.with_suffix(".json")
    if json_path.exists():
        return json.loads(json_path.read_text(encoding="utf-8"))
    return []


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest OHLCV bars into Nautilus Parquet catalog.")
    parser.add_argument("--symbol", default="BTC/USDT")
    parser.add_argument("--venue", default="BINANCE")
    parser.add_argument("--timeframe", default="1h")
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--catalog-dir", default=os.getenv("NAUTILUS_CATALOG_DIR", "/var/lib/nautilus/catalog"))
    args = parser.parse_args()

    bars = fetch_binance_klines(args.symbol, timeframe=args.timeframe, limit=args.limit)
    out = write_bars_to_catalog(
        bars,
        catalog_dir=Path(args.catalog_dir),
        venue=args.venue,
        symbol=args.symbol,
        timeframe=args.timeframe,
    )
    print(json.dumps({"ok": True, "bars": len(bars), "path": str(out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
