"""Reproducible local benchmark for the pure Policy Engine."""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from soviak.app.application.policy_engine import PolicyEngine
from soviak.app.domain.contracts import ActionRequest
from soviak.app.domain.policy import PolicyDocument


def percentile(values: list[float], rank: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, int((len(ordered) - 1) * rank))
    return ordered[index]


def run(count: int) -> dict[str, object]:
    engine = PolicyEngine()
    policy = PolicyDocument(
        policy_id="benchmark-policy",
        version=1,
        organization_id="org-benchmark",
        allowed_tools=frozenset({"search"}),
        allowed_operations=frozenset({"read"}),
    )
    now = datetime(2026, 1, 1, tzinfo=UTC)
    latencies: list[float] = []
    outcomes: dict[str, int] = {}
    started = time.perf_counter()
    for index in range(count):
        request = ActionRequest(
            request_id=uuid5(NAMESPACE_URL, f"soviak-benchmark:{index}"),
            agent_id="agent-benchmark",
            tool="search" if index % 10 else "unknown",
            operation="read",
        )
        begin = time.perf_counter_ns()
        decision = engine.evaluate(request, policy, organization_id="org-benchmark", now=now)
        latencies.append((time.perf_counter_ns() - begin) / 1_000_000)
        outcomes[decision.outcome] = outcomes.get(decision.outcome, 0) + 1
    elapsed = time.perf_counter() - started
    return {
        "requests": count,
        "p50_ms": round(percentile(latencies, 0.50), 6),
        "p95_ms": round(percentile(latencies, 0.95), 6),
        "p99_ms": round(percentile(latencies, 0.99), 6),
        "evaluations_per_second": round(count / elapsed, 2),
        "outcomes": outcomes,
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "processor": platform.processor(),
            "timestamp_utc": datetime.now(UTC).isoformat(),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--requests", type=int, default=10_000)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.requests < 1 or args.requests > 1_000_000:
        raise SystemExit("--requests must be between 1 and 1000000")
    result = run(args.requests)
    serialized = json.dumps(result, indent=2, sort_keys=True)
    print(serialized)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

