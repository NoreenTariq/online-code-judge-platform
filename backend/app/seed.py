import argparse
from datetime import datetime, timedelta, timezone
import logging

from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.security import hash_password
from app.db import SessionLocal
from app.models import (
    AIAssessment,
    Problem,
    Submission,
    SubmissionTestResult,
    SystemConfig,
    Test,
    TestCase,
    TestEnrollment,
    TestProblem,
    User,
    utcnow,
)
from app.services.config_service import DEFAULT_PLATFORM_SETTINGS

logger = logging.getLogger("ocj.seed")


def _make_starter(fn_hint: str) -> dict[str, str]:
    return {
        "python": f"# {fn_hint}\nimport sys\n\ndef solve():\n    data = sys.stdin.read().strip().split()\n    # Write your solution here\n    pass\n\nif __name__ == '__main__':\n    solve()\n",
        "cpp": f"// {fn_hint}\n#include <iostream>\nusing namespace std;\n\nint main() {{\n    ios::sync_with_stdio(false);\n    cin.tie(nullptr);\n    // Write your solution here\n    return 0;\n}}\n",
        "c": f"// {fn_hint}\n#include <stdio.h>\n\nint main(void) {{\n    // Write your solution here\n    return 0;\n}}\n",
        "java": f"// {fn_hint}\nimport java.util.*;\n\npublic class Main {{\n    public static void main(String[] args) {{\n        Scanner sc = new Scanner(System.in);\n        // Write your solution here\n    }}\n}}\n",
        "javascript": f"// {fn_hint}\nconst fs = require('fs');\nconst input = fs.readFileSync(0, 'utf8').trim();\n// Write your solution here\n",
    }


DEMO_PROBLEMS = [
    {
        "title": "Two Sum Indices",
        "difficulty": "easy",
        "tags": ["arrays", "hashmap"],
        "statement_md": "Given an integer `n`, target `T`, and `n` integers, print the 0-based indices `i j` (`i < j`) of two numbers summing to `T`, or `-1` if none exists.",
        "input_format": "Line 1: `n T`\nLine 2: `n` space-separated integers.",
        "output_format": "Two integers `i j` or `-1`.",
        "constraints_md": "2 <= n <= 10^5, -10^9 <= a[i], T <= 10^9. Expected O(n) time.",
        "marking_notes": "Prefer O(n) hash map over O(n^2) nested loops.",
        "ref_code": "import sys\nd = list(map(int, sys.stdin.read().split()))\nn, t = d[0], d[1]\narr = d[2:2+n]\nseen = {}\nfor i, x in enumerate(arr):\n    if t - x in seen:\n        print(seen[t - x], i)\n        sys.exit(0)\n    seen[x] = i\nprint(-1)\n",
        "cases": [
            (True, "4 9\n2 7 11 15\n", "0 1\n"),
            (True, "3 6\n3 2 4\n", "1 2\n"),
            (False, "2 6\n3 3\n", "0 1\n"),
            (False, "4 100\n1 2 3 4\n", "-1\n"),
            (False, "5 0\n-3 4 3 90 1\n", "0 2\n"),
            (False, "3 -10\n-5 -5 10\n", "0 1\n"),
            (False, "5 10\n5 1 2 3 5\n", "0 4\n"),
            (False, "4 1\n10 -9 4 5\n", "0 1\n"),
            (False, "2 0\n0 0\n", "0 1\n"),
            (False, "6 11\n1 4 5 6 8 2\n", "2 3\n"),
        ],
    },
    {
        "title": "Balanced Brackets Validator",
        "difficulty": "easy",
        "tags": ["stack", "strings"],
        "statement_md": "Given a string of brackets `()[]{}`, print `YES` if balanced and `NO` otherwise.",
        "input_format": "A single line string `s`.",
        "output_format": "`YES` or `NO`.",
        "constraints_md": "1 <= |s| <= 10^5.",
        "marking_notes": "Use a stack in O(n).",
        "ref_code": "import sys\ns = sys.stdin.read().strip()\nst = []\np = {')':'(', ']':'[', '}':'{'}\nfor ch in s:\n    if ch in '([{':\n        st.append(ch)\n    elif not st or st.pop() != p.get(ch):\n        print('NO')\n        sys.exit(0)\nprint('YES' if not st else 'NO')\n",
        "cases": [
            (True, "()[]{}\n", "YES\n"),
            (True, "([)]\n", "NO\n"),
            (False, "{[()]}\n", "YES\n"),
            (False, "(\n", "NO\n"),
            (False, ")\n", "NO\n"),
            (False, "(((())))\n", "YES\n"),
            (False, "{[(])}\n", "NO\n"),
            (False, "[({})](())\n", "YES\n"),
            (False, "[]{}()[\n", "NO\n"),
            (False, "{{{{}}}}\n", "YES\n"),
        ],
    },
    {
        "title": "Maximum Subarray Sum",
        "difficulty": "medium",
        "tags": ["dp", "kadane", "arrays"],
        "statement_md": "Find the contiguous non-empty subarray with the largest sum and print that sum.",
        "input_format": "Line 1: `n`\nLine 2: `n` integers.",
        "output_format": "Single integer: maximum subarray sum.",
        "constraints_md": "1 <= n <= 10^5, -10^4 <= a[i] <= 10^4. Use Kadane's O(n) algorithm.",
        "marking_notes": "Must handle all-negative arrays properly.",
        "ref_code": "import sys\nd = list(map(int, sys.stdin.read().split()))\narr = d[1:1+d[0]]\nbest = cur = arr[0]\nfor x in arr[1:]:\n    cur = max(x, cur + x)\n    best = max(best, cur)\nprint(best)\n",
        "cases": [
            (True, "9\n-2 1 -3 4 -1 2 1 -5 4\n", "6\n"),
            (True, "1\n1\n", "1\n"),
            (False, "5\n5 4 -1 7 8\n", "23\n"),
            (False, "4\n-5 -2 -9 -1\n", "-1\n"),
            (False, "3\n0 0 0\n", "0\n"),
            (False, "6\n-1 2 3 -4 5 1\n", "7\n"),
            (False, "2\n-10 5\n", "5\n"),
            (False, "5\n1 2 3 4 5\n", "15\n"),
            (False, "4\n10 -20 15 5\n", "20\n"),
            (False, "3\n-3 -2 -1\n", "-1\n"),
        ],
    },
    {
        "title": "Binary Search Lower Bound",
        "difficulty": "easy",
        "tags": ["binary-search", "arrays"],
        "statement_md": "Given a sorted array of `n` integers and a target `x`, print the smallest 0-based index `i` such that `a[i] >= x`, or `-1` if all elements are `< x`.",
        "input_format": "Line 1: `n x`\nLine 2: `n` sorted integers.",
        "output_format": "Single integer index or `-1`.",
        "constraints_md": "1 <= n <= 10^5. Expected O(log n).",
        "marking_notes": "Should use binary search, not linear scan.",
        "ref_code": "import sys, bisect\nd = list(map(int, sys.stdin.read().split()))\nn, x = d[0], d[1]\narr = d[2:2+n]\nidx = bisect.bisect_left(arr, x)\nprint(idx if idx < n else -1)\n",
        "cases": [
            (True, "5 4\n1 2 4 4 7\n", "2\n"),
            (True, "4 10\n1 3 5 7\n", "-1\n"),
            (False, "4 0\n1 3 5 7\n", "0\n"),
            (False, "1 5\n5\n", "0\n"),
            (False, "1 6\n5\n", "-1\n"),
            (False, "5 3\n3 3 3 3 3\n", "0\n"),
            (False, "6 6\n1 2 3 4 5 6\n", "5\n"),
            (False, "4 -5\n-10 -5 0 5\n", "1\n"),
            (False, "5 2\n1 1 2 3 4\n", "2\n"),
            (False, "3 100\n10 20 30\n", "-1\n"),
        ],
    },
    {
        "title": "Merge Intervals Count",
        "difficulty": "medium",
        "tags": ["sorting", "intervals"],
        "statement_md": "Given `n` intervals `[l, r]`, merge all overlapping intervals and print the resulting merged intervals sorted by start, one per line (`l r`).",
        "input_format": "Line 1: `n`\nNext `n` lines: `l r`.",
        "output_format": "Merged intervals `l r`, one per line.",
        "constraints_md": "1 <= n <= 10^5, 0 <= l <= r <= 10^9.",
        "marking_notes": "Sort by start time in O(n log n).",
        "ref_code": "import sys\nd = list(map(int, sys.stdin.read().split()))\nn = d[0]\nivals = sorted((d[1+2*i], d[2+2*i]) for i in range(n))\nres = []\nfor l, r in ivals:\n    if not res or res[-1][1] < l:\n        res.append([l, r])\n    else:\n        res[-1][1] = max(res[-1][1], r)\nprint('\\n'.join(f'{l} {r}' for l, r in res))\n",
        "cases": [
            (True, "4\n1 3\n2 6\n8 10\n15 18\n", "1 6\n8 10\n15 18\n"),
            (True, "2\n1 4\n4 5\n", "1 5\n"),
            (False, "1\n5 10\n", "5 10\n"),
            (False, "3\n1 10\n2 3\n4 8\n", "1 10\n"),
            (False, "3\n5 7\n1 2\n3 4\n", "1 2\n3 4\n5 7\n"),
            (False, "3\n1 3\n2 4\n3 5\n", "1 5\n"),
            (False, "2\n0 0\n0 0\n", "0 0\n"),
            (False, "4\n10 12\n1 5\n3 8\n7 11\n", "1 12\n"),
            (False, "2\n1 2\n3 4\n", "1 2\n3 4\n"),
            (False, "3\n2 6\n1 4\n5 9\n", "1 9\n"),
        ],
    },
    {
        "title": "Fibonacci Modulo 10^9+7",
        "difficulty": "easy",
        "tags": ["dp", "math"],
        "statement_md": "Print the `n`-th Fibonacci number modulo `1000000007`, where `F(0)=0, F(1)=1`.",
        "input_format": "Single integer `n`.",
        "output_format": "`F(n) mod 1000000007`.",
        "constraints_md": "0 <= n <= 10^6. O(n) iterative or matrix exponentiation.",
        "marking_notes": "Exponential recursion will TLE.",
        "ref_code": "import sys\nMOD = 10**9 + 7\nn = int(sys.stdin.read().strip())\na, b = 0, 1\nfor _ in range(n):\n    a, b = b, (a + b) % MOD\nprint(a)\n",
        "cases": [
            (True, "0\n", "0\n"),
            (True, "10\n", "55\n"),
            (False, "1\n", "1\n"),
            (False, "2\n", "1\n"),
            (False, "5\n", "5\n"),
            (False, "20\n", "6765\n"),
            (False, "50\n", "586268941\n"),
            (False, "100\n", "687995182\n"),
            (False, "1000\n", "517691607\n"),
            (False, "50000\n", "544942611\n"),
        ],
    },
    {
        "title": "Count Connected Components",
        "difficulty": "medium",
        "tags": ["graphs", "bfs", "dfs", "union-find"],
        "statement_md": "Given an undirected graph with `n` vertices (`1..n`) and `m` edges, print the number of connected components.",
        "input_format": "Line 1: `n m`\nNext `m` lines: `u v`.",
        "output_format": "Single integer: connected components.",
        "constraints_md": "1 <= n <= 10^5, 0 <= m <= 2*10^5.",
        "marking_notes": "Use BFS/DFS or Disjoint Set Union.",
        "ref_code": "import sys\nd = list(map(int, sys.stdin.read().split()))\nn, m = d[0], d[1]\nparent = list(range(n + 1))\ndef find(x):\n    while parent[x] != x:\n        parent[x] = parent[parent[x]]\n        x = parent[x]\n    return x\ncomps = n\nfor i in range(m):\n    u, v = find(d[2+2*i]), find(d[3+2*i])\n    if u != v:\n        parent[u] = v\n        comps -= 1\nprint(comps)\n",
        "cases": [
            (True, "5 3\n1 2\n2 3\n4 5\n", "2\n"),
            (True, "4 0\n", "4\n"),
            (False, "1 0\n", "1\n"),
            (False, "4 3\n1 2\n2 3\n3 4\n", "1\n"),
            (False, "4 4\n1 2\n2 3\n3 1\n1 4\n", "1\n"),
            (False, "6 2\n1 2\n5 6\n", "4\n"),
            (False, "3 3\n1 1\n2 2\n3 3\n", "3\n"),
            (False, "5 4\n1 2\n1 3\n1 4\n1 5\n", "1\n"),
            (False, "6 3\n1 2\n3 4\n5 6\n", "3\n"),
            (False, "4 2\n1 2\n1 2\n", "3\n"),
        ],
    },
    {
        "title": "Shortest Path in Unweighted Graph",
        "difficulty": "medium",
        "tags": ["graphs", "bfs"],
        "statement_md": "Given an undirected unweighted graph with `n` nodes (`1..n`) and `m` edges, print the shortest distance from node `1` to node `n`, or `-1` if unreachable.",
        "input_format": "Line 1: `n m`\nNext `m` lines: `u v`.",
        "output_format": "Shortest distance or `-1`.",
        "constraints_md": "1 <= n <= 10^5, 0 <= m <= 2*10^5.",
        "marking_notes": "Use BFS.",
        "ref_code": "import sys\nfrom collections import deque\nd = list(map(int, sys.stdin.read().split()))\nn, m = d[0], d[1]\ng = [[] for _ in range(n + 1)]\nfor i in range(m):\n    u, v = d[2+2*i], d[3+2*i]\n    g[u].append(v)\n    g[v].append(u)\ndist = [-1] * (n + 1)\ndist[1] = 0\nq = deque([1])\nwhile q:\n    u = q.popleft()\n    for v in g[u]:\n        if dist[v] == -1:\n            dist[v] = dist[u] + 1\n            q.append(v)\nprint(dist[n])\n",
        "cases": [
            (True, "4 4\n1 2\n2 3\n3 4\n1 4\n", "1\n"),
            (True, "4 2\n1 2\n3 4\n", "-1\n"),
            (False, "1 0\n", "0\n"),
            (False, "5 4\n1 2\n2 3\n3 4\n4 5\n", "4\n"),
            (False, "5 5\n1 2\n2 5\n1 3\n3 4\n4 5\n", "2\n"),
            (False, "3 0\n", "-1\n"),
            (False, "2 1\n1 2\n", "1\n"),
            (False, "6 5\n1 2\n2 3\n3 5\n5 6\n1 4\n", "4\n"),
            (False, "4 3\n1 2\n2 3\n3 1\n", "-1\n"),
            (False, "4 4\n1 2\n2 4\n1 3\n3 4\n", "2\n"),
        ],
    },
    {
        "title": "0/1 Knapsack Maximum Value",
        "difficulty": "hard",
        "tags": ["dp", "knapsack"],
        "statement_md": "Given `n` items with weights `w[i]` and values `v[i]`, and capacity `W`, print the maximum total value achievable without exceeding `W`.",
        "input_format": "Line 1: `n W`\nNext `n` lines: `w[i] v[i]`.",
        "output_format": "Single integer: maximum value.",
        "constraints_md": "1 <= n <= 200, 1 <= W <= 10^4.",
        "marking_notes": "O(n * W) 1D DP expected.",
        "ref_code": "import sys\nd = list(map(int, sys.stdin.read().split()))\nn, W = d[0], d[1]\ndp = [0] * (W + 1)\nfor i in range(n):\n    w, v = d[2+2*i], d[3+2*i]\n    for cap in range(W, w - 1, -1):\n        if dp[cap - w] + v > dp[cap]:\n            dp[cap] = dp[cap - w] + v\nprint(dp[W])\n",
        "cases": [
            (True, "3 50\n10 60\n20 100\n30 120\n", "220\n"),
            (True, "2 3\n4 10\n5 20\n", "0\n"),
            (False, "1 5\n5 42\n", "42\n"),
            (False, "4 7\n1 1\n3 4\n4 5\n5 7\n", "9\n"),
            (False, "3 4\n4 20\n3 15\n1 10\n", "25\n"),
            (False, "3 6\n2 3\n3 4\n4 6\n", "9\n"),
            (False, "2 10\n5 10\n5 10\n", "20\n"),
            (False, "4 10\n6 30\n3 14\n4 16\n2 9\n", "46\n"),
            (False, "3 1\n2 5\n3 6\n1 2\n", "2\n"),
            (False, "4 8\n2 3\n3 4\n4 5\n5 6\n", "10\n"),
        ],
    },
    {
        "title": "Euclidean Distance Precision",
        "difficulty": "easy",
        "tags": ["math", "geometry"],
        "statement_md": "Given two 2D points `(x1, y1)` and `(x2, y2)`, print their Euclidean distance.",
        "input_format": "Four numbers: `x1 y1 x2 y2`.",
        "output_format": "Floating-point Euclidean distance (verified within 1e-6).",
        "constraints_md": "-10^6 <= coordinates <= 10^6.",
        "marking_notes": "Demonstrates float_tolerance output mode.",
        "output_mode": "float_tolerance",
        "ref_code": "import sys, math\nx1, y1, x2, y2 = map(float, sys.stdin.read().split())\nprint(f'{math.hypot(x2 - x1, y2 - y1):.9f}')\n",
        "cases": [
            (True, "0 0 3 4\n", "5.000000\n"),
            (True, "1 1 2 2\n", "1.414213562\n"),
            (False, "0 0 0 0\n", "0.0\n"),
            (False, "-3 -4 0 0\n", "5.0\n"),
            (False, "1 2 4 6\n", "5.0\n"),
            (False, "0 0 1 2\n", "2.236067977\n"),
            (False, "2.5 3.5 5.5 7.5\n", "5.0\n"),
            (False, "-1 -1 1 1\n", "2.828427125\n"),
            (False, "10 0 0 0\n", "10.0\n"),
            (False, "0 5 12 0\n", "13.0\n"),
        ],
    },
]


def seed_essentials(db: Session) -> User:
    settings = get_settings()
    settings.validate_production_safety()

    if not db.get(SystemConfig, "platform_settings"):
        cfg = dict(DEFAULT_PLATFORM_SETTINGS)
        cfg["ai_judge_enabled"] = settings.AI_JUDGE_ENABLED
        db.add(SystemConfig(key="platform_settings", value_json=cfg))

    admin_email = settings.ADMIN_EMAIL.lower().strip()
    admin = db.query(User).filter(User.email == admin_email).first()
    if not admin:
        admin = User(
            email=admin_email,
            name=settings.ADMIN_NAME,
            role="admin",
            password_hash=hash_password(settings.ADMIN_PASSWORD),
            is_active=True,
            is_verified=True,
        )
        db.add(admin)
        db.flush()
    db.commit()
    db.refresh(admin)
    return admin


def seed_demo(db: Session) -> None:
    admin = seed_essentials(db)

    # 2 Judges
    judges: list[User] = []
    for idx, (name, email) in enumerate(
        [("Dr. Ada Lovelace", "judge1@codejudge.local"), ("Prof. Alan Turing", "judge2@codejudge.local")], start=1
    ):
        u = db.query(User).filter(User.email == email).first()
        if not u:
            u = User(
                email=email,
                name=name,
                role="teacher",
                password_hash=hash_password("JudgePass123!"),
                is_active=True,
                is_verified=True,
            )
            db.add(u)
            db.flush()
        judges.append(u)

    # 10 Students
    students: list[User] = []
    for idx in range(1, 11):
        email = f"student{idx}@codejudge.local"
        u = db.query(User).filter(User.email == email).first()
        if not u:
            u = User(
                email=email,
                name=f"Student {idx:02d}",
                role="student",
                password_hash=hash_password("StudentPass123!"),
                is_active=True,
                is_verified=True,
            )
            db.add(u)
            db.flush()
        students.append(u)

    # 10 Problems (each 2 public + 8 hidden + starter code + reference solution)
    seeded_problems: list[Problem] = []
    for idx, spec in enumerate(DEMO_PROBLEMS):
        p = db.query(Problem).filter(Problem.title == spec["title"]).first()
        if not p:
            p = Problem(
                author_id=judges[idx % len(judges)].id,
                title=spec["title"],
                statement_md=spec["statement_md"],
                input_format=spec["input_format"],
                output_format=spec["output_format"],
                constraints_md=spec["constraints_md"],
                marking_notes=spec["marking_notes"],
                difficulty=spec["difficulty"],
                tags=spec["tags"],
                time_limit_ms=2000,
                memory_limit_mb=256,
                output_limit_bytes=65536,
                marks=100.0,
                starter_code=_make_starter(spec["title"]),
                reference_solution_lang="python",
                reference_solution_code=spec["ref_code"],
                reference_verified=True,
                output_mode=spec.get("output_mode", "ignore_trailing_whitespace"),
                float_tolerance=1e-6,
                stop_on_first_fail=False,
                execution_weight_pct=80,
                ai_weight_pct=20,
                status="published",
                is_bank_reusable=True,
            )
            db.add(p)
            db.flush()
            for cidx, (is_pub, sin, sout) in enumerate(spec["cases"]):
                db.add(
                    TestCase(
                        problem_id=p.id,
                        order_index=cidx,
                        is_public=is_pub,
                        stdin_text=sin,
                        expected_output=sout,
                        weight=1.0,
                        notes="Public sample" if is_pub else f"Hidden case {cidx}",
                    )
                )
        seeded_problems.append(p)

    # 1 Ready Test with Access Code
    test = db.query(Test).filter(Test.access_code == "OCJ-DEMO26").first()
    now = datetime.now(timezone.utc)
    if not test:
        test = Test(
            creator_id=judges[0].id,
            title="Midterm Algorithmic Assessment (Demo)",
            description="Sample coding exam with 3 curated problems across arrays, stacks, and DP.",
            start_time=now - timedelta(hours=1),
            end_time=now + timedelta(days=30),
            duration_minutes=90,
            allowed_languages=["python", "cpp", "c", "java", "javascript"],
            submission_limit=10,
            scoring_mode="partial",
            attempt_selection="best",
            wrong_attempt_penalty=0.0,
            access_code="OCJ-DEMO26",
            access_password_hash=None,
            results_released=False,
            leaderboard_enabled=True,
        )
        db.add(test)
        db.flush()
        for idx, prob in enumerate(seeded_problems[:3]):
            db.add(TestProblem(test_id=test.id, problem_id=prob.id, order_index=idx, max_marks=100.0))

    # Sample Submissions with different verdicts (idempotent)
    if db.query(Submission).filter(Submission.test_id == test.id).count() == 0:
        sample_specs = [
            (students[0], seeded_problems[0], "python", DEMO_PROBLEMS[0]["ref_code"], "Accepted", 10, 100.0, 95.0, False, None, "likely_correct", []),
            (students[1], seeded_problems[0], "python", "print('0 1')", "Wrong Answer", 2, 20.0, 10.0, True, "AI flagged: hardcoded_output; Passed 20% but hardcoded sample", "likely_incorrect", ["hardcoded_output"]),
            (students[2], seeded_problems[1], "python", "while True:\n    pass", "Time Limit Exceeded", 0, 0.0, 5.0, False, None, "likely_incorrect", ["inefficient_code"]),
            (students[3], seeded_problems[1], "cpp", "int main( { return 0; }", "Compilation Error", 0, 0.0, None, False, None, "unavailable", []),
            (students[4], seeded_problems[2], "python", "print(1 / 0)", "Runtime Error", 0, 0.0, 0.0, False, None, "likely_incorrect", []),
        ]
        for idx, (stu, prob, lang, code, verdict, passed, exec_s, ai_s, flagged, flag_reason, ai_assess, ai_flags) in enumerate(sample_specs, start=1):
            enr = db.query(TestEnrollment).filter(TestEnrollment.test_id == test.id, TestEnrollment.student_id == stu.id).first()
            if not enr:
                db.add(
                    TestEnrollment(
                        test_id=test.id,
                        student_id=stu.id,
                        joined_at=now - timedelta(minutes=30),
                        started_at=now - timedelta(minutes=30),
                        effective_end_time=now + timedelta(minutes=60),
                    )
                )
            final_s = round(exec_s * 0.8 + (ai_s * 0.2 if ai_s is not None else 0.0), 2) if ai_s is not None else exec_s
            sub = Submission(
                test_id=test.id,
                problem_id=prob.id,
                student_id=stu.id,
                language=lang,
                code=code,
                status="finished",
                verdict=verdict,
                passed_count=passed,
                total_count=len(prob.test_cases),
                execution_score=exec_s,
                ai_score=ai_s,
                final_score=final_s,
                disagreement_flagged=flagged,
                disagreement_reason=flag_reason,
                compile_output="error: expected ')' before '{' token" if verdict == "Compilation Error" else None,
                max_time_ms=42 if verdict == "Accepted" else (2000 if verdict == "Time Limit Exceeded" else 15),
                max_memory_kb=9400,
                attempt_number=1,
                completed_at=utcnow(),
            )
            db.add(sub)
            db.flush()
            for cidx, tc in enumerate(prob.test_cases):
                c_verdict = "Accepted" if cidx < passed else verdict
                if verdict == "Compilation Error":
                    c_verdict = "Compilation Error"
                db.add(
                    SubmissionTestResult(
                        submission_id=sub.id,
                        test_case_id=tc.id,
                        is_public=tc.is_public,
                        verdict=c_verdict,
                        time_ms=25,
                        memory_kb=9200,
                        actual_output=tc.expected_output if c_verdict == "Accepted" else "",
                        stderr="",
                        earned_weight=tc.weight if c_verdict == "Accepted" else 0.0,
                        max_weight=tc.weight,
                    )
                )
            if ai_s is not None:
                db.add(
                    AIAssessment(
                        submission_id=sub.id,
                        status="completed",
                        model_name="llama-3.3-70b-versatile",
                        prompt_version="v2.1-injection-hardened",
                        assessment=ai_assess,
                        score=ai_s,
                        reasoning=f"Seeded sample AI evaluation for {verdict} submission.",
                        issues=[] if verdict == "Accepted" else [f"Verdict observed: {verdict}"],
                        time_complexity="O(N)" if verdict == "Accepted" else "Unknown",
                        space_complexity="O(N)" if verdict == "Accepted" else "O(1)",
                        readability="good" if verdict == "Accepted" else "poor",
                        confidence=0.92,
                        flags=ai_flags,
                        raw_response="{}",
                    )
                )

    db.commit()
    logger.info("Seed completed successfully (admin=%s, problems=%d)", admin.email, len(seeded_problems))


def main() -> None:
    parser = argparse.ArgumentParser(description="Idempotent OCJ database seeder")
    parser.add_argument("--essentials", action="store_true", help="Seed only admin and platform settings")
    parser.add_argument("--demo", action="store_true", help="Seed essentials plus demo judges, students, problems, and test")
    args = parser.parse_args()

    settings = get_settings()
    db = SessionLocal()
    try:
        if args.essentials:
            seed_essentials(db)
        elif args.demo or settings.SEED_DEMO:
            seed_demo(db)
        else:
            seed_essentials(db)
    finally:
        db.close()


if __name__ == "__main__":
    main()
