import http from "k6/http";
import { check, sleep } from "k6";

const BASE = __ENV.BASE_URL || "http://localhost:8000";
const VUS = Number(__ENV.VUS || 10);

export const options = {
  vus: VUS,
  duration: __ENV.DURATION || "45s",
  thresholds: {
    http_req_failed: ["rate<0.05"],
    http_req_duration: ["p(95)<5000"],
  },
};

export default function () {
  const idx = (__VU % 10) + 1;
  const loginRes = http.post(
    `${BASE}/api/auth/login`,
    JSON.stringify({ email: `student${idx}@codejudge.local`, password: "StudentPass123!" }),
    { headers: { "Content-Type": "application/json" } }
  );
  check(loginRes, { "login ok": (r) => r.status === 200 });
  const tok = loginRes.json("access_token");
  const headers = { "Content-Type": "application/json", Authorization: `Bearer ${tok}` };

  const joinRes = http.post(`${BASE}/api/student/tests/join`, JSON.stringify({ access_code: "OCJ-DEMO26" }), { headers });
  check(joinRes, { "join ok": (r) => r.status === 200 });
  const tid = joinRes.json("test_id");

  const svRes = http.get(`${BASE}/api/student/tests/${tid}`, { headers });
  check(svRes, {
    "solve view ok": (r) => r.status === 200,
    "no hidden leak": (r) => !r.body.includes("Hidden case"),
  });
  const pid = svRes.json("problems.0.id");

  http.put(
    `${BASE}/api/student/tests/${tid}/drafts`,
    JSON.stringify({ problem_id: pid, language: "python", code: "print('0 1')" }),
    { headers }
  );

  const runRes = http.post(
    `${BASE}/api/submissions/run`,
    JSON.stringify({ test_id: tid, problem_id: pid, language: "python", code: "print('0 1')" }),
    { headers }
  );
  check(runRes, { "run ok": (r) => r.status === 200 });

  const subRes = http.post(
    `${BASE}/api/submissions`,
    JSON.stringify({ test_id: tid, problem_id: pid, language: "python", code: "print('0 1')" }),
    { headers }
  );
  check(subRes, { "submit accepted or in-flight": (r) => r.status === 202 || r.status === 409 });

  sleep(1);
}
