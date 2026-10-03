"""
Simple load test against a RUNNING server (real HTTP, real middleware).

    python scripts/loadtest.py --base http://127.0.0.1:8000 --key ayk_... --seconds 20 --concurrency 20

Reports requests/second, latency percentiles and error rate per scenario, and exits 1 if a target is
missed. Targets below are PROPOSED defaults; agree real ones with the owner for the production
hardware (docs/runbooks/performance.md). Numbers measured on a laptop with SQLite are indicative only.
"""
from __future__ import annotations

import argparse
import asyncio
import statistics
import sys
import time
from typing import Awaitable, Callable, Dict, List

import httpx

TARGET_P95_MS = 250.0
TARGET_ERROR_RATE = 0.001

SCENARIOS: Dict[str, Callable[[httpx.AsyncClient], Awaitable[httpx.Response]]] = {
    "GET /$expand?q=kasa": lambda c: c.get("/$expand", params={"q": "kasa"}),
    "POST /$translate (code)": lambda c: c.post("/$translate", json={"source_code": "kAsaH"}),
    "GET /fhir/CodeSystem/$lookup": lambda c: c.get("/fhir/CodeSystem/$lookup", params={"code": "kAsaH"}),
    "GET /fhir/ValueSet/$expand?filter=cough": lambda c: c.get("/fhir/ValueSet/$expand", params={"filter": "cough"}),
    "GET /health": lambda c: c.get("/health"),
}


async def run(base: str, key: str, name: str, call, seconds: float, concurrency: int) -> Dict[str, float]:
    latencies: List[float] = []
    errors = 0
    stop = time.perf_counter() + seconds

    async with httpx.AsyncClient(base_url=base, headers={"Authorization": f"Bearer {key}"}, timeout=30) as client:
        async def worker() -> None:
            nonlocal errors
            while time.perf_counter() < stop:
                t0 = time.perf_counter()
                try:
                    r = await call(client)
                    ok = r.status_code < 500 and r.status_code not in (401, 403, 429)
                except httpx.HTTPError:
                    ok = False
                latencies.append((time.perf_counter() - t0) * 1000)
                if not ok:
                    errors += 1

        started = time.perf_counter()
        await asyncio.gather(*(worker() for _ in range(concurrency)))
        elapsed = time.perf_counter() - started

    latencies.sort()
    n = len(latencies)
    pct = lambda p: latencies[min(n - 1, int(n * p))]  # noqa: E731
    return {
        "requests": n, "rps": n / elapsed, "p50": statistics.median(latencies), "p95": pct(0.95),
        "p99": pct(0.99), "max": latencies[-1], "error_rate": errors / n if n else 1.0,
    }


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--key", required=True)
    ap.add_argument("--seconds", type=float, default=15)
    ap.add_argument("--concurrency", type=int, default=20)
    ap.add_argument("--only", default="", help="run only scenarios whose name contains this text")
    args = ap.parse_args()

    failed = False
    print(f"{'scenario':<42}{'reqs':>7}{'rps':>8}{'p50ms':>8}{'p95ms':>8}{'p99ms':>8}{'err%':>7}")
    for name, call in SCENARIOS.items():
        if args.only and args.only.lower() not in name.lower():
            continue
        r = await run(args.base, args.key, name, call, args.seconds, args.concurrency)
        bad = r["p95"] > TARGET_P95_MS or r["error_rate"] > TARGET_ERROR_RATE
        failed |= bad
        print(f"{name:<42}{r['requests']:>7}{r['rps']:>8.0f}{r['p50']:>8.1f}{r['p95']:>8.1f}{r['p99']:>8.1f}"
              f"{r['error_rate'] * 100:>7.2f}{'  MISS' if bad else ''}")
    print(f"\ntargets: p95 <= {TARGET_P95_MS:.0f} ms, error rate <= {TARGET_ERROR_RATE * 100:.1f}%")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
