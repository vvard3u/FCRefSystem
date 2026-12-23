"""Local-only fixture for FCRefSystem. Each run gets a new, disposable database and a child JAR."""

import base64
from contextlib import contextmanager
from dataclasses import dataclass
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import uuid

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
JAR = ROOT / "backend/target/fc-ref-system-0.1.0-SNAPSHOT.jar"
HOST = "127.0.0.1"
PORT = int(os.environ.get("PGPORT", "5432"))
ADMIN = ("admin", "admin")
MEMBER = ("member", "member")
REVIEWERS = {"privileged-1": ("privileged", "privileged"), "privileged-2": ("privileged2", "privileged2")}
VOTER = REVIEWERS["privileged-1"]
BLOCK = {"category": "review", "reason": "protocol missing"}
SUPPORT = {"choice": "SUPPORT", "reason": "complete"}


def connect(name):
    return psycopg.connect(dbname=name, host=HOST, hostaddr=HOST, port=PORT, autocommit=True, connect_timeout=5)


@contextmanager
def database():
    with connect("postgres") as master:
        if master.info.server_version // 10000 != 16:
            raise RuntimeError("Use PostgreSQL 16 on a local test cluster")
        name = "fcr_test_" + uuid.uuid4().hex
        identifier = sql.Identifier(name)
        master.execute(sql.SQL("create database {} template template0").format(identifier))
        try:
            with connect(name) as db:
                yield db
        finally:
            master.execute(sql.SQL("drop database {} with (force)").format(identifier))


def stage(code):
    return dict(id=code, name=code, type="TASK", attemptLimit=2, dueDays=7,
                thresholdPercent=50, criteria="Result", requiresSubmission=True)


@dataclass(frozen=True)
class Applicant:
    id: str
    user_id: str
    auth: tuple
    reviewer_id: str
    invitation_id: str
    registered: str
    stage: str

    @property
    def reviewer(self):
        return REVIEWERS[self.reviewer_id]

    def path(self, operation):
        return f"/candidates/{self.id}/{operation}"


class Server:
    def __init__(self, db):
        self.db = db
        self.process = None
        self.log = None
        self.port = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.stop()

    @property
    def url(self):
        return f"http://{HOST}:{self.port}"

    def start(self):
        if self.process is not None or not self.db.info.dbname.startswith("fcr_test_"):
            raise RuntimeError("Expected an unused test database")
        if not JAR.is_file():
            raise FileNotFoundError(f"Build first with mvn -f backend/pom.xml package: {JAR.name}")
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            self.port = sock.getsockname()[1]
        # Always point the JAR at the new local database. Never reuse development credentials or data.
        env = {k: v for k, v in os.environ.items() if not k.startswith(("SPRING_", "DATABASE_", "APP_"))}
        env["DATABASE_USERNAME"] = self.db.info.user
        env["DATABASE_PASSWORD"] = os.getenv("PGPASSWORD", "")
        self.log = tempfile.TemporaryFile()
        try:
            url = f"jdbc:postgresql://{HOST}:{PORT}/{self.db.info.dbname}"
            self.process = subprocess.Popen([
                "java", "-Xmx768m", "-jar", str(JAR), f"--spring.datasource.url={url}",
                f"--server.address={HOST}", f"--server.port={self.port}", "--app.member-invitation-quota=3",
            ], stdout=self.log, stderr=subprocess.STDOUT, env=env, cwd=JAR.parent)
            # Startup on a busy WSL host is separate from the timed HTTP operations.
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    break
                try:
                    if self.get("/session")["id"] == "admin-1":
                        return
                except (OSError, AssertionError):
                    time.sleep(0.2)
            self.log.seek(0)
            status = self.process.poll()
            reason = "not ready after 180 s" if status is None else f"exit code {status}"
            raise RuntimeError(f"JAR startup failed ({reason})\n" + self.log.read().decode(errors="replace")[-1600:])
        except BaseException:
            self.stop()
            raise

    def stop(self):
        if self.process is not None:
            self.process.terminate()
            try:
                self.process.wait(timeout=12)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process = None
        if self.log:
            self.log.close()

    def rows(self, query, *args):
        return self.db.execute(query, args).fetchall()

    def one(self, query, *args):
        values = self.rows(query, *args)
        if len(values) != 1:
            raise AssertionError(f"Expected one row, got {len(values)} for {query}")
        return values[0]

    def exchange(self, path, auth, body=None, *, method=None, expected=200, token=None):
        method = method or ("GET" if body is None else "POST")
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        elif auth:
            encoded = base64.b64encode(":".join(auth).encode()).decode()
            headers["Authorization"] = "Basic " + encoded
        payload = None
        if body is not None:
            payload = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        conn = HTTPConnection(HOST, self.port, timeout=20)
        try:
            start = time.perf_counter()
            conn.request(method, "/api" + path, payload, headers)
            response = conn.getresponse()
            raw = response.read()
            duration = time.perf_counter() - start
        finally:
            conn.close()
        if response.status != expected:
            raise AssertionError(f"{method} {path}: expected HTTP {expected}, got {response.status} ({duration:.3f}s)")
        data = json.loads(raw) if raw and "json" in response.getheader("Content-Type", "") else None
        return data, duration, len(raw), response.status

    def get(self, path="/snapshot", auth=ADMIN, **kwargs):
        return self.exchange(path, auth, **kwargs)[0]

    def post(self, path, auth, body=None, **kwargs):
        return self.exchange(path, auth, body or {}, **kwargs)[0]

    def rules(self, *codes):
        return self.post("/regulations", ADMIN, {"name": "Testing", "description": "Fixture",
                                                  "stages": [stage(code) for code in codes]})

    def register(self, name=None):
        user = name or ("Candidate " + uuid.uuid4().hex[:10])
        link = self.post("/invitations", MEMBER, {"comment": "test", "requestId": uuid.uuid4().hex})
        result = self.post("/invitations/activate", None, {"token": link["token"], "fullName": user})
        card = result["candidate"]
        return Applicant(card["id"], card["candidateUserId"], (result["username"], result["password"]),
                         card["stages"][0]["assignedInterviewerUserId"], link["id"], card["registeredAt"],
                         card["currentStageId"])

    def submit(self, person, result, **kwargs):
        return self.post(person.path("stage-results"), person.auth,
                         {"requestId": person.id + "-" + result, "result": result}, **kwargs)

    def judge(self, person, verdict, report="evidence"):
        return self.post(person.path("verdicts"), person.reviewer, {"verdict": verdict, "report": report})

    def ready(self):
        person = self.register()
        self.submit(person, "first")
        self.judge(person, "PASSED")
        return person

    def card(self, person, auth=ADMIN):
        cards = self.get(auth=auth)["candidates"]
        return next(c for c in cards if c["id"] == person.id)


@contextmanager
def application():
    with database() as db, Server(db) as app:
        yield app
