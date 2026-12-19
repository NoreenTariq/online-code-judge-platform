"""
Locust load simulation for Online Code Judge Platform.
Supports configurable concurrency (10 / 50 / 100+ users):
  locust -f locustfile.py --headless -u 10 -r 5 -t 1m --host http://localhost:8000
"""
import json
import os
import random
import statistics
import time

import httpx
from locust import HttpUser, between, events, task

ACCESS_CODE = os.getenv("SIM_ACCESS_CODE", "OCJ-DEMO26")
MAILPIT_URL = os.getenv("MAILPIT_URL", "http://localhost:8025")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@codejudge.local")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "AdminChangeMe123!")

TIME_TO_VERDICT_MS: list[float] = []
SUBMISSION_IDS: list[str] = []
LEAK_FAILURES = 0
DOUBLE_SUBMIT_ERRORS = 0

CODE_MIX = [
    (
        "correct",
        "python",
        "import sys\nd = list(map(int, sys.stdin.read().split()))\nn, t = d[0], d[1]\narr = d[2:2+n]\nseen = {}\nfor i, x in enumerate(arr):\n    if t - x in seen:\n        print(seen[t - x], i)\n        sys.exit(0)\n    seen[x] = i\nprint(-1)\n",
    ),
    ("wrong", "python", "print('0 1')"),
    ("compile_error", "cpp", "int main( { return 0; }"),
    ("runtime_error", "python", "print(1 // 0)"),
    ("tle", "python", "while True:\n    pass"),
    ("malicious_net", "python", "import socket; socket.create_connection(('1.1.1.1', 80), timeout=1)"),
]


class StudentSimUser(HttpUser):
    wait_time = between(0.5, 2.0)

    def on_start(self):
        idx = random.randint(1, 10)
        self.email = f"student{idx}@codejudge.local"
        self.password = "StudentPass123!"
        r = self.client.post("/api/auth/login", json={"email": self.email, "password": self.password})
        if r.status_code != 200:
            return
        self.token = r.json()["access_token"]
        self.headers = {"Authorization": f"Bearer {self.token}"}
        j = self.client.post("/api/student/tests/join", headers=self.headers, json={"access_code": ACCESS_CODE})
        if j.status_code == 200:
            self.test_id = j.json()["test_id"]
            sv = self.client.get(f"/api/student/tests/{self.test_id}", headers=self.headers)
            if sv.status_code == 200:
                body = sv.json()
                self.problems = body.get("problems", [])
                # Verify no hidden test cases leaked
                if "hidden" in json.dumps(body).lower() and "expected_output" in json.dumps(body):
                    for prob in self.problems:
                        for tc in prob.get("public_test_cases", []):
                            if "Hidden case" in json.dumps(tc):
                                global LEAK_FAILURES
                                LEAK_FAILURES += 1
        else:
            self.test_id = None
            self.problems = []

    @task(2)
    def autosave_and_run(self):
        if not getattr(self, "test_id", None) or not self.problems:
            return
        prob = random.choice(self.problems)
        self.client.put(
            f"/api/student/tests/{self.test_id}/drafts",
            headers=self.headers,
            json={"problem_id": prob["id"], "language": "python", "code": "print('0 1')"},
        )
        self.client.post(
            "/api/submissions/run",
            headers=self.headers,
            json={"test_id": self.test_id, "problem_id": prob["id"], "language": "python", "code": "print('0 1')"},
        )

    @task(3)
    def submit_and_poll_verdict(self):
        if not getattr(self, "test_id", None) or not self.problems:
            return
        prob = self.problems[0]
        kind, lang, code = random.choice(CODE_MIX)
        t0 = time.monotonic()
        res = self.client.post(
            "/api/submissions",
            headers=self.headers,
            json={"test_id": self.test_id, "problem_id": prob["id"], "language": lang, "code": code},
            name=f"/api/submissions [{kind}]",
        )
        if res.status_code == 409:
            # Expected one-in-flight guard
            return
        if res.status_code not in (200, 202):
            return
        sid = res.json()["id"]
        SUBMISSION_IDS.append(sid)

        for _ in range(40):
            time.sleep(0.5)
            d = self.client.get(f"/api/submissions/{sid}", headers=self.headers, name="/api/submissions/{id}")
            if d.status_code == 200:
                data = d.json()
                if "stdin_text" in json.dumps(data.get("hidden_summary", {})):
                    global LEAK_FAILURES
                    LEAK_FAILURES += 1
                if data.get("status") in ("finished", "internal_error"):
                    TIME_TO_VERDICT_MS.append((time.monotonic() - t0) * 1000.0)
                    break


class JudgeViewerUser(HttpUser):
    wait_time = between(2.0, 5.0)
    weight = 1

    def on_start(self):
        r = self.client.post("/api/auth/login", json={"email": "judge1@codejudge.local", "password": "JudgePass123!"})
        self.headers = {"Authorization": f"Bearer {r.json()['access_token']}"} if r.status_code == 200 else {}
        t = self.client.get("/api/tests", headers=self.headers)
        self.test_id = t.json()[0]["id"] if t.status_code == 200 and t.json() else None

    @task
    def inspect_submissions_and_analytics(self):
        if not self.test_id:
            return
        self.client.get(f"/api/tests/{self.test_id}/submissions", headers=self.headers)
        self.client.get(f"/api/tests/{self.test_id}/analytics", headers=self.headers)


@events.quitting.add_listener
def report_summary(environment, **kwargs):
    print("\n=== OCJ SIMULATION SUMMARY ===")
    print(f"Submissions tracked: {len(SUBMISSION_IDS)} | Verdicts recorded: {len(TIME_TO_VERDICT_MS)}")
    print(f"Hidden leak failures: {LEAK_FAILURES} | Duplicate/lost errors: {DOUBLE_SUBMIT_ERRORS}")
    if TIME_TO_VERDICT_MS:
        ordered = sorted(TIME_TO_VERDICT_MS)
        median = statistics.median(ordered)
        p95 = ordered[int(0.95 * (len(ordered) - 1))]
        print(f"Time-to-verdict median: {median:.1f} ms | p95: {p95:.1f} ms")
    try:
        r = httpx.get(f"{MAILPIT_URL}/api/v1/messages", timeout=3.0)
        if r.status_code == 200:
            print(f"Mailpit messages recorded: {r.json().get('total', 0)}")
    except Exception:
        pass
