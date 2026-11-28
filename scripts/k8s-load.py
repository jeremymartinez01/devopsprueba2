#!/usr/bin/env python3
"""Bounded HTTP load for the local deployment, using only the standard library."""

import argparse
import http.client
import json
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080/health/live/")
    parser.add_argument("--host", default="devsu.local", help="HTTP Host header")
    parser.add_argument("--seconds", type=int, default=120)
    parser.add_argument("--concurrency", type=int, default=12)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 600 or not 1 <= args.concurrency <= 64:
        parser.error("Use 1..600 seconds and 1..64 concurrent workers.")
    url = urlsplit(args.url)
    if url.scheme not in {"http", "https"} or not url.hostname:
        parser.error("A valid HTTP or HTTPS URL is required.")
    path = url.path or "/"
    if url.query:
        path += "?" + url.query
    connection_class = (
        http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    )
    started = time.monotonic()
    deadline = started + args.seconds

    def worker(_):
        connection = connection_class(url.hostname, url.port, timeout=5)
        statuses = Counter()
        error_types = Counter()
        latencies = []
        try:
            while time.monotonic() < deadline:
                before = time.monotonic()
                try:
                    connection.request(
                        "GET", path,
                        headers={"Host": args.host, "User-Agent": "devsu-local-load-test"},
                    )
                    response = connection.getresponse()
                    response.read()
                    statuses[str(response.status)] += 1
                except (OSError, http.client.HTTPException) as error:
                    statuses["connection_error"] += 1
                    error_types[type(error).__name__] += 1
                    connection.close()
                latencies.append(time.monotonic() - before)
        finally:
            connection.close()
        return statuses, error_types, latencies

    statuses = Counter()
    error_types = Counter()
    latencies = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
        for counts, errors_by_type, durations in executor.map(worker, range(args.concurrency)):
            statuses.update(counts)
            error_types.update(errors_by_type)
            latencies.extend(durations)
    elapsed = time.monotonic() - started
    latencies.sort()
    total = sum(statuses.values())
    errors = sum(count for status, count in statuses.items() if not status.startswith("2"))
    result = {
        "url": args.url,
        "host": args.host,
        "concurrency": args.concurrency,
        "seconds": round(elapsed, 2),
        "requests": total,
        "requests_per_second": round(total / elapsed, 2),
        "errors": errors,
        "statuses": dict(statuses),
        "error_types": dict(error_types),
        "p95_ms": round(latencies[int((len(latencies) - 1) * .95)] * 1000, 2)
        if latencies else None,
    }
    print(json.dumps(result, indent=2))
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
