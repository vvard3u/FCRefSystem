"""PERF-01..05 and STRESS-01..05. JMeter sends HTTP requests to a disposable local JAR."""

import argparse
import base64
import csv
from collections import Counter, defaultdict
from datetime import datetime
import json
from math import ceil
import os
from pathlib import Path
import platform
import shutil
import subprocess
from tempfile import TemporaryDirectory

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


def request(op, person, account, path, body, expression, expected):
    auth = base64.b64encode(":".join(account).encode()).decode()
    return [op, person.id, auth, "GET" if body is None else "POST", path,
            "" if body is None else json.dumps(body), expression, expected]


def jmeter(app, scripts, output, *, seconds=60, pause=0, loops=-1):
    """Supply one private CSV per thread. Keep credentials and response bodies out of the JTL."""
    exe = shutil.which("jmeter") or Path.home() / ".local/share/fcref/apache-jmeter-5.6.3/bin/jmeter"
    if not Path(exe).is_file():
        raise FileNotFoundError("Apache JMeter 5.6.3 is required. See docs/tests.md")
    plan = Path(__file__).with_name("selection.jmx").resolve()
    output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as work:
        for i, rows in enumerate(scripts, 1):
            with (Path(work) / f"{i}.csv").open("w", newline="") as file:
                csv.writer(file, delimiter="|", quoting=csv.QUOTE_NONE, quotechar=None).writerows(rows)
        subprocess.run([exe, "-n", "-t", plan, "-l", output, "-j", output.with_suffix(".log"),
                        f"-Jdata={work}", f"-Jport={app.port}", f"-Jusers={len(scripts)}",
                        f"-Jduration={seconds}", f"-Jpause={int(pause * 1000)}", f"-Jloops={loops}",
                        "-Jsample_variables=op,card", "-Jjmeter.save.saveservice.timestamp_format=ms"],
                       check=True, timeout=seconds + 90, cwd=work)
    with output.open() as file:
        samples = list(csv.DictReader(file))
    check(samples, "JMeter emitted no samples")
    print(f"JMeter: {output}", flush=True)
    return samples


def record(sample):
    return dict(op=sample["op"], ms=int(sample["elapsed"]), bytes=int(sample["bytes"]),
                code=sample["responseCode"], ok=sample["success"] == "true" and sample["responseCode"] == "200")


def individual(app, people, output):
    a, b, c, d, e = people[-5:]
    app.submit(b, "b")
    app.submit(c, "c")
    app.judge(c, "PASSED")
    steps = [
        request("read", a, ADMIN, "/snapshot", None, "$.candidates.length()", len(people)),
        request("invite", a, MEMBER, "/invitations", {"requestId": "perf", "comment": "PERF-03"},
                "$.status", "ACTIVE"),
        request("submit", a, a.auth, a.path("stage-results"), {"requestId": "perf-submit", "result": "first"},
                "$.state", "SUBMITTED"),
        request("verdict", b, b.reviewer, b.path("verdicts"), {"verdict": "RETRY", "report": "update"},
                "$.attemptNumber", 2),
        request("vote", c, VOTER, c.path("votes"), SUPPORT, "$.choice", "SUPPORT"),
        request("block", d, d.reviewer, d.path("blocks"), BLOCK, "$.active", "true"),
        request("role", e, ADMIN, f"/users/{e.user_id}/roles", {"role": "MODERATOR"}, "$.id", e.user_id),
    ]
    rows = jmeter(app, [steps], output, loops=len(steps))
    check([r["op"] for r in rows] == [s[0] for s in steps], "Incomplete JMeter profile")
    check(app.one("select count(*) from invitations where author_user_id='member-1' and status='ACTIVE'") == (1,), "invite")
    check(app.card(a)["stages"][0]["state"] == "SUBMITTED", "submit")
    check(app.card(b)["stages"][0]["attemptNumber"] == 2, "verdict")
    check(app.card(c)["votingSessions"][0]["votes"][0]["choice"] == "SUPPORT", "vote")
    check(app.card(d)["status"] == "BLOCKED", "block")
    check("MODERATOR" in app.get("/session", e.auth)["roles"], "role")
    return validate([record(row) for row in rows])


def cycle(person, auth):
    status = f"$.candidates[?(@.id=='{person.id}')].status"
    return [
        request("read", person, auth, "/snapshot", None, status, "IN_PROGRESS"),
        request("block", person, auth, person.path("blocks"), BLOCK, "$.active", "true"),
        request("read", person, auth, "/snapshot", None, status, "BLOCKED"),
        request("unblock", person, auth, person.path("unblock"), {"reason": "cleared"}, "$.active", "false"),
    ]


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
        folder = Path(args.results).resolve() / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        initial = individual(app, people, folder / "profile.jtl") if profile else True
        participants = people[:users]
        scripts = [cycle(person, account) for person, account in zip(participants, accounts)]
        samples = jmeter(app, scripts, folder / f"{users}-{trial}.jtl",
                         seconds=args.warmup + args.seconds, pause=args.pause)
        start = min(int(s["timeStamp"]) for s in samples)
        rows = []
        writes = Counter()
        observed = defaultdict(set)
        complete = len({s["threadName"] for s in samples}) == users
        for sample in samples:
            result = record(sample)
            card = sample["card"]
            if result["ok"] and result["op"] != "read":
                writes[card] += 1
            if int(sample["timeStamp"]) - start >= args.warmup * 1000 or not result["ok"]:
                rows.append(result)
                observed[card].add(result["op"])
        for person in participants:
            complete &= observed[person.id] == {"read", "block", "unblock"}
            status = app.one("select status from candidates where id=%s", person.id)[0]
            count = app.one("select count(*) from selection_events where candidate_id=%s "
                            "and event_type in ('CANDIDATE_BLOCKED','CANDIDATE_UNBLOCKED')", person.id)[0]
            check(count == writes[person.id] and status == ("BLOCKED" if count % 2 else "IN_PROGRESS"),
                  f"STRESS-03: inconsistent status or event count for {person.id}. Stop.")
        if args.samples:
            with open(args.samples, "a", encoding="utf-8") as output:
                for row in rows:
                    output.write(json.dumps(dict(users=users, trial=trial, **row)) + "\n")
        passed = validate(rows) and complete and initial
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
    parser.add_argument("--results", default="backend/target/jmeter", help="folder for JMeter JTL and logs")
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
