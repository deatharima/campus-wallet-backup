"""Database failure experiment. Usage: python3 scripts/db_failure_demo.py one|two

one = stop yb2 (a Raft majority of 2 out of 3 is still alive)
two = stop yb2 and yb3 (majority is lost, writes must fail)

Small transfers run all the time. The script stops the nodes, starts them again,
and reports what clients saw. Needs ADMIN_TOKEN, SENDER_ID and RECEIVER_ID.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from decimal import Decimal

API = "http://localhost:8000"
AMOUNT = "0.10"
WARMUP, DOWN, AFTER = 20, 75, 60          # seconds
TABLES = ["accounts", "transfers", "ledger_entries", "files"]
COMPOSE = ["docker", "compose", "--profile", "cluster"]
SENDER, RECEIVER = os.environ["SENDER_ID"], os.environ["RECEIVER_ID"]
results, lock, finished = [], threading.Lock(), threading.Event()

def say(text):
    print(time.strftime("%H:%M:%S"), text, flush=True)

def compose(*args, timeout=180):
    try:
        done = subprocess.run([*COMPOSE, *args], capture_output=True, text=True, timeout=timeout)
        return done.stdout
    except subprocess.TimeoutExpired:
        return ""

def show_leaders(title):
    say(f"TABLET LEADERS {title}")
    for table in TABLES:
        out = compose("exec", "-T", "yb1", "bin/yb-admin", "--master_addresses",
                      "yb1:7100,yb2:7100,yb3:7100", "list_tablets", "ysql.yugabyte", table,
                      timeout=25)
        print(f"   {table:15}", " ".join(re.findall(r"(yb\d):9100", out)) or "no answer", flush=True)

def balances():
    with urllib.request.urlopen(f"{API}/accounts", timeout=60) as reply:
        rows = {a["account_id"]: Decimal(a["balance"]) for a in json.load(reply)}
    return rows[SENDER], rows[RECEIVER]

def send(key):
    body = json.dumps({"from_account": SENDER, "to_account": RECEIVER, "amount": AMOUNT}).encode()
    request = urllib.request.Request(f"{API}/transfers", body, {
        "Content-Type": "application/json", "Idempotency-Key": key,
        "X-Admin-Token": os.environ["ADMIN_TOKEN"]})
    try:
        with urllib.request.urlopen(request, timeout=90) as reply:
            return reply.status, ""
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()[:120]
    except OSError as error:
        return 0, str(error)

def client():
    while not finished.is_set():
        key, start = f"fail-{uuid.uuid4()}", time.time()
        status, detail = send(key)
        end = time.time()
        with lock:
            results.append((start, end, status, key))
        if status not in (200, 201) or end - start > 3:
            say(f"   request: HTTP {status}, {end - start:.1f} s {detail}")
        time.sleep(1)

def main(mode):
    nodes = {"one": ["yb2"], "two": ["yb2", "yb3"]}[mode]
    before = balances()
    say(f"EXPERIMENT: stop {nodes}. Sender {before[0]}, receiver {before[1]}")
    show_leaders("before")
    clients = [threading.Thread(target=client) for _ in range(4)]
    for thread in clients:
        thread.start()
    time.sleep(WARMUP)

    stop_sent = time.time()
    say(f"STOPPING {nodes}")
    compose("stop", *nodes)
    down = time.time()
    say(f"NODES ARE DOWN ({down - stop_sent:.1f} s). Take a screenshot of http://localhost:15433")
    time.sleep(10)
    show_leaders("while down")
    time.sleep(max(0, DOWN - (time.time() - down)))

    start_sent = time.time()
    say(f"STARTING {nodes}")
    compose("start", *nodes)
    while time.time() < start_sent + 300:
        time.sleep(5)
        with lock:
            recovered = any(s > start_sent and code == 201 for s, _, code, _ in results)
        if recovered and time.time() > start_sent + AFTER:
            break
    finished.set()
    for thread in clients:
        thread.join()
    show_leaders("after recovery")

    good = sorted(end for _, end, code, _ in results if code == 201)
    failed = [r for r in results if r[2] not in (200, 201)]
    normal = sorted(e - s for s, e, c, _ in results if c == 201 and e < stop_sent)
    during = [r for r in results if r[0] > down and r[1] < start_sent]
    print("\n=== RESULT")
    print(f"requests: {len(results)}, success: {len(good)}, failed: {len(failed)}")
    if normal:
        print(f"median latency before failure: {normal[len(normal) // 2] * 1000:.0f} ms")
    print(f"while nodes were down: success {sum(r[2] == 201 for r in during)}, "
          f"failed {sum(r[2] not in (200, 201) for r in during)}")
    print(f"longest time without a successful transfer: "
          f"{max((b - a for a, b in zip(good, good[1:])), default=0):.1f} s")
    first = next((end for s, end, c, _ in sorted(results, key=lambda r: r[1])
                  if c == 201 and end > start_sent), None)
    if mode == "two" and first:
        print(f"first success after the start command: {first - start_sent:.1f} s")

    # A failed answer does not say whether the commit happened. The same key is safe to repeat.
    retried = [send(key)[0] for *_, key in failed]
    print(f"failed requests repeated with the same key: {len(retried)} "
          f"(posted now: {retried.count(201)}, had been posted before: {retried.count(200)}, "
          f"still failing: {sum(c not in (200, 201) for c in retried)})")
    posted = len(good) + sum(c in (200, 201) for c in retried)
    after, moved = balances(), posted * Decimal(AMOUNT)
    print(f"sender {before[0]} -> {after[0]}, receiver {before[1]} -> {after[1]}, expected move {moved}")
    correct = before[0] - after[0] == moved == after[1] - before[1]
    print("MONEY CHECK:", "PASSED" if correct else "FAILED")

main(sys.argv[1])
