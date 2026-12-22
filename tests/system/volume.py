"""VOL-01..05. Defaults to 500 candidates created through HTTP, then one extra candidate."""

import argparse
from collections import Counter
from datetime import datetime

from harness import ADMIN, MEMBER, application


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def prepare(app, total):
    app.rules("task", "second")
    people = []
    for number in range(1, total + 1):
        people.append(app.register(f"Candidate {number:04d}"))
        if number % 50 == 0:
            print(f"Prepared {number}/{total}", flush=True)
    return people


def measure(app, expected):
    data, seconds, size, _ = app.exchange("/snapshot", ADMIN)
    ids = [card["id"] for card in data["candidates"]]
    check(len(ids) == len(set(ids)) == len(expected), "VOL-01: duplicate or missing candidate")
    check(set(ids) == {p.id for p in expected}, "VOL-01: wrong set of identifiers")
    db_ids = app.rows("select id from candidates")
    check({row[0] for row in db_ids} == set(ids), "VOL-01: API and database disagree")
    check(app.one("select count(*) from candidates")[0] == len(expected), "VOL-01: SQL count")
    print(f"{len(ids)} cards, DB {app.one('select pg_database_size(current_database())')[0]} bytes, "
          f"snapshot {size} bytes in {seconds:.3f}s", flush=True)
    return data


def exercise(app, people):
    data = measure(app, people)
    cards = {card["id"]: card for card in data["candidates"]}
    samples = [people[0], people[len(people) // 2], people[-1]]
    originals = {}
    for p in samples:
        card = cards[p.id]
        check((card["invitationId"], card["invitedByUserId"], card["registeredAt"], card["currentStageId"])
              == (p.invitation_id, "member-1", p.registered, "task"), "VOL-02: registration")
        originals[p.id] = p.id + "-first"
        app.submit(p, originals[p.id])
        verdict = app.judge(p, "RETRY", "revise " + p.id)
        check((verdict["attemptNumber"], verdict["decidedByUserId"]) == (2, p.reviewer_id), "VOL-03: decision")
        answer = app.submit(p, p.id + "-second")
        check(answer["attemptNumber"] == 2 and answer["state"] == "SUBMITTED", "VOL-03: retry")
    after = app.get()
    for card in after["candidates"]:
        key = card["id"]
        if key in originals:
            check(card["stages"][0]["submittedResult"] == key + "-second", "VOL-03: wrong result owner")
        else:
            check(card == cards[key], "VOL-03: another candidate changed")
    for p in samples:
        events = [e for e in after["events"] if e["candidateId"] == p.id]
        expected = Counter(INVITATION_ACTIVATED=1, CANDIDATE_REGISTERED=1, STAGE_ASSIGNED=1,
                           STAGE_RESULT_SUBMITTED=2, VERDICT_RECORDED=1)
        check(Counter(e["type"] for e in events) == expected, "VOL-04: missing or repeated event")
        facts = {(e["id"], e["aggregateId"], e["type"], datetime.fromisoformat(e["occurredAt"])) for e in events}
        rows = app.rows("select id,aggregate_id,event_type,occurred_at from selection_events where candidate_id=%s", p.id)
        check(len(facts) == len(events) and set(rows) == facts, "VOL-04: journal differs from SQL")
    measure(app, people)
    extra = app.register("Extra candidate")
    measure(app, [*people, extra])
    check(app.get("/session", MEMBER)["id"] == "member-1", "Unexpected session")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cards", type=int, default=500)
    args = parser.parse_args()
    if not 3 <= args.cards <= 500:
        parser.error("--cards must be between 3 and 500")
    with application() as server:
        exercise(server, prepare(server, args.cards))
    print("VOL-01..05 PASS" if args.cards == 500 else "Smoke only, not an acceptance run")
