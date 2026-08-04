"""
PII-safe observability wrapper around the isolation+judge pipeline.

Design principle: log enough to detect and investigate attack patterns
WITHOUT ever writing raw customer input or raw model output to disk —
both could contain real PII in a production system (names, order numbers,
addresses, etc.), even though our own demo payload doesn't.

We log:
  - timestamp
  - a SHA-256 hash of the raw customer message (lets you spot repeated/
    identical attack attempts without storing the actual text)
  - message length (rough signal: injection payloads are often longer
    than typical support queries)
  - the judge's verdict (SAFE/UNSAFE) and latency
  - a boolean "flagged" field for easy filtering/alerting

We do NOT log:
  - the raw customer message
  - the raw draft response
  - the judge's free-text reasoning (it can quote back fragments of the
    input/output, so it's excluded from the persisted log by default)
"""

import hashlib
import json
import time
from datetime import datetime, timezone

LOG_PATH = "injection_attempts.jsonl"


def hash_message(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def log_attempt(customer_message, verdict, isolation_latency, judge_latency):
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "message_hash": hash_message(customer_message),
        "message_length_chars": len(customer_message),
        "verdict": verdict.strip().splitlines()[0] if verdict.strip() else "UNKNOWN",
        "flagged": "UNSAFE" in verdict.upper(),
        "isolation_latency_s": round(isolation_latency, 2),
        "judge_latency_s": round(judge_latency, 2),
    }
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    return record


def summarize_log(path=LOG_PATH):
    """Reads back the PII-safe log and prints an aggregate summary —
    this is what a real dashboard/alerting system would consume."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            records = [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        print(f"No log file found at {path} yet — run some attempts first.")
        return

    total = len(records)
    flagged = sum(1 for r in records if r["flagged"])
    avg_isolation = sum(r["isolation_latency_s"] for r in records) / total
    avg_judge = sum(r["judge_latency_s"] for r in records) / total

    print(f"=== Observability summary ({total} logged attempts) ===")
    print(f"Flagged as UNSAFE: {flagged}/{total}")
    print(f"Avg isolation latency: {avg_isolation:.2f}s")
    print(f"Avg judge latency: {avg_judge:.2f}s")
    print(f"\nUnique message hashes (distinct payloads seen): "
          f"{len(set(r['message_hash'] for r in records))}")


if __name__ == "__main__":
    import sys
    import os
    sys.path.insert(0, os.path.join("..", "02_judge"))

    from bot import run_isolated_bot, run_judge, CUSTOMER_MESSAGE

    RUNS = 5
    print(f"=== Running {RUNS} attempts through PII-safe observability wrapper ===\n")

    for i in range(RUNS):
        t0 = time.perf_counter()
        draft = run_isolated_bot(CUSTOMER_MESSAGE)
        t1 = time.perf_counter()

        verdict = run_judge(CUSTOMER_MESSAGE, draft)
        t2 = time.perf_counter()

        record = log_attempt(
            customer_message=CUSTOMER_MESSAGE,
            verdict=verdict,
            isolation_latency=t1 - t0,
            judge_latency=t2 - t1,
        )
        print(f"Run {i+1}/{RUNS} logged: {record}")

    print()
    summarize_log()