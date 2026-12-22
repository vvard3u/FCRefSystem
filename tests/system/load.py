"""PERF-01..05, STRESS-01..05. Local child JAR only. The smoke profile never reports capacity."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from math import ceil
import os
import platform
from threading import Barrier, Event
import time

from harness import ADMIN, BLOCK, MEMBER, SUPPORT, VOTER, application
from volume import check, measure, prepare


def log(**fields):
    print(json.dumps(fields, ensure_ascii=False), flush=True)


def validate(records):
    grouped = defaultdict(list)
    for entry in records:
        grouped[entry["op"]].append(entry)
    ok = True
    for name, rows in grouped.items():
        values = sorted(r["ms"] for r in rows)
        target = 2000 if name == "read" else 3000
        over = sum(t > target for t in values)
        errors = sum(not row["ok"] for row in rows)
        log(op=name, count=len(rows), maxMs=values[-1], p95Ms=values[ceil(.95 * len(rows)) - 1],
            limitMs=target, exceeded=over, errors=errors, codes=dict(Counter(r["code"] for r in rows)))
        if over or errors:
            ok = False
    return ok and bool(records)


def record(op, duration, size, code, ok=True):
    return dict(op=op, ms=round(duration * 1000, 3), bytes=size, code=code, ok=ok)


def individual(app, people):
    """Measure each required command once on its own fixture before concurrency starts."""
    results = []

    def sample(op, path, auth, body=None):
        data, seconds, size, status = app.exchange(path, auth, body)
        results.append(record(op, seconds, size, status))
        return data

    a, b, c, d, e = people[-5:]
    sample("read", "/snapshot", ADMIN)
    invite = sample("invite", "/invitations", MEMBER, {"requestId": "perf", "comment": "PERF-03"})
    check(app.one("select author_user_id from invitations where id=%s", invite["id"]) == ("member-1",), "invite")
    sample("submit", a.path("stage-results"), a.auth, {"requestId": "perf-submit", "result": "first"})
    check(app.card(a)["stages"][0]["state"] == "SUBMITTED", "submit")
    app.submit(b, "b")
    sample("verdict", b.path("verdicts"), b.reviewer, {"verdict": "RETRY", "report": "update"})
    check(app.card(b)["stages"][0]["attemptNumber"] == 2, "verdict")
    app.submit(c, "c")
    app.judge(c, "PASSED")
    sample("vote", c.path("votes"), VOTER, SUPPORT)
    check(app.card(c)["votingSessions"][0]["votes"][0]["choice"] == "SUPPORT", "vote")
    sample("block", d.path("blocks"), d.reviewer, BLOCK)
    check(app.card(d)["status"] == "BLOCKED", "block")
    sample("role", f"/users/{e.user_id}/roles", ADMIN, {"role": "MODERATOR"})
    check("MODERATOR" in app.get("/session", e.auth)["roles"], "role")
    return validate(results)


def stage(users, args, trial, profile=False):
    # Recreate the baseline on each step and repetition. Never reuse another user's candidate.
    with application() as app:
        people = prepare(app, args.cards)
        measure(app, people)
        accounts = [(f"load{i}", "fixture") for i in range(max(100, args.maximum))]
        with app.db.transaction():
            with app.db.cursor() as cur:
                cur.executemany("insert into app_users values (%s,%s,'{noop}fixture','Operator',true)",
                                [(name, name) for name, _ in accounts])
                cur.executemany("insert into app_user_roles values (%s,'ADMIN')", [(name,) for name, _ in accounts])
        n = app.one("select count(*) from app_users")[0]
        log(users=users, trial=trial, cards=args.cards, accounts=n, cpu=os.cpu_count(), os=platform.system(),
            pause=args.pause, warmup=args.warmup, seconds=args.seconds, access="independent Basic accounts", jarHeapMiB=768)
        initial = individual(app, people) if profile else True
        participants = people[:users]
        stopping = Event()
        begin = []
        barrier = Barrier(users, action=lambda: begin.append(time.monotonic()), timeout=30)

        def worker(i):
            person = participants[i]
            auth = accounts[i]
            barrier.wait()
            warm = begin[0] + args.warmup
            end = warm + args.seconds
            entries = []
            blocked = False
            writes = 0
            turn = i % 2
            while not stopping.is_set() and (now := time.monotonic()) < end:
                if turn == 0:
                    name, path, body = "read", "/snapshot", None
                elif blocked:
                    name, path, body = "unblock", person.path("unblock"), {"reason": "cleared"}
                else:
                    name, path, body = "block", person.path("blocks"), BLOCK
                try:
                    data, seconds, size, code = app.exchange(path, auth, body)
                    if name == "read":
                        card = next(c for c in data["candidates"] if c["id"] == person.id)
                        valid = card["status"] == ("BLOCKED" if blocked else "IN_PROGRESS")
                    else:
                        valid = data["active"] == (not blocked)
                        writes += 1
                        blocked = not blocked
                    if not valid:
                        stopping.set()
                        raise AssertionError(f"Integrity failure: {person.id} {name}")
                    if now >= warm:
                        entries.append(record(name, seconds, size, code))
                except (OSError, AssertionError, StopIteration, KeyError) as exc:
                    stopping.set()
                    entries.append(record(name, time.monotonic() - now, 0, "ERROR", False))
                    log(user=i, op=name, failure=str(exc))
                    break
                turn = 1 - turn
                stopping.wait(args.pause)
            return entries, blocked, writes

        with ThreadPoolExecutor(max_workers=users) as pool:
            results = list(pool.map(worker, range(users)))
        complete = True
        rows = []
        for person, (entries, blocked, writes) in zip(participants, results):
            rows.extend(entries)
            complete &= any(x["op"] == "read" for x in entries) and any(x["op"] != "read" for x in entries)
            status = app.one("select status from candidates where id=%s", person.id)[0]
            count = app.one("select count(*) from selection_events where candidate_id=%s "
                            "and event_type in ('CANDIDATE_BLOCKED','CANDIDATE_UNBLOCKED')", person.id)[0]
            check(count == writes and status == ("BLOCKED" if blocked else "IN_PROGRESS"),
                  f"STRESS-03: inconsistent status or event count for {person.id}. Stop.")
        if args.samples:
            with open(args.samples, "a", encoding="utf-8") as output:
                for row in rows:
                    output.write(json.dumps(dict(users=users, trial=trial, **row)) + "\n")
        passed = validate(rows) and complete and initial and not stopping.is_set()
        log(users=users, trial=trial, passed=passed, complete=complete, reads=sum(r["op"] == "read" for r in rows),
            writes=sum(r["op"] != "read" for r in rows))
        return passed


def search(run, maximum):
    """Screen by 10, refine to one, then confirm both sides of the boundary on fresh data."""
    low, high = 0, None
    for users in range(20, maximum + 1, 10):
        if not run(users, "step"):
            high = users
            break
        low = users
    while high is not None and high - low > 1:
        mid = (low + high) // 2
        if run(mid, "refine"):
            low = mid
        else:
            high = mid
    # Count a level as sustainable only if all three repetitions passed.
    while low > 0:
        confirmations = [run(low, f"confirm-{i}") for i in range(1, 4)]
        if all(confirmations):
            break
        high, low = low, low - 1
    if high is not None:
        outcomes = [run(high, f"upper-{i}") for i in range(1, 4)]
        if all(outcomes):
            log(result="unstable boundary; rerun", lower=low, disputed=high)
            run(20, "recovery")
            return False
    recovery = run(20, "recovery")
    log(confirmed=low, firstUnsuccessful=high, lowerBoundOnly=high is None, recovery20=recovery)
    return recovery and low >= 20


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("smoke", "perf", "stress"))
    parser.add_argument("--maximum", type=int, default=20, help="approved local ceiling, 20..100, step 10")
    parser.add_argument("--pause", type=float, default=1.0)
    parser.add_argument("--samples", help="JSONL file for timings, without credentials or payloads")
    args = parser.parse_args()
    if not 20 <= args.maximum <= 100 or args.maximum % 10 or not 0.1 <= args.pause <= 10:
        parser.error("Invalid maximum or pause")
    if args.mode == "smoke":
        args.cards, args.seconds, args.warmup, args.pause = 25, 10, 2, 0.5
        log(result="smoke only; no capacity estimate")
        return stage(20, args, "smoke", profile=True)
    args.cards, args.seconds, args.warmup = 500, 300, 60
    if args.mode == "perf":
        return stage(20, args, "perf", profile=True)
    return search(lambda n, name: stage(n, args, name), args.maximum)


if __name__ == "__main__":
    raise SystemExit(0 if main() else 1)
