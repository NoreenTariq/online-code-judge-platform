"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { apiFetch, API_URL, getStoredToken, logoutUser } from "@/lib/api";

export default function JudgeDashboard() {
  const router = useRouter();
  const [me, setMe] = useState<any>(null);
  const [tab, setTab] = useState<"problems" | "tests" | "grading">("problems");
  const [problems, setProblems] = useState<any[]>([]);
  const [tests, setTests] = useState<any[]>([]);
  const [selectedProblem, setSelectedProblem] = useState<any>(null);
  const [selectedTestId, setSelectedTestId] = useState<string>("");
  const [submissions, setSubmissions] = useState<any[]>([]);
  const [drafts, setDrafts] = useState<any[]>([]);
  const [integrity, setIntegrity] = useState<any[]>([]);
  const [analytics, setAnalytics] = useState<any>(null);
  const [aiProposals, setAiProposals] = useState<any[]>([]);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  // Problem creation form
  const [pTitle, setPTitle] = useState("");
  const [pStatement, setPStatement] = useState("");
  const [pDiff, setPDiff] = useState("medium");
  const [pOutputMode, setPOutputMode] = useState("ignore_trailing_whitespace");
  const [pExecPct, setPExecPct] = useState(80);
  const [pRefLang, setPRefLang] = useState("python");
  const [pRefCode, setPRefCode] = useState("import sys\nprint(sys.stdin.read().strip())\n");

  // Test creation form
  const [tTitle, setTTitle] = useState("");
  const [tDuration, setTDuration] = useState(60);
  const [tCode, setTCode] = useState("");
  const [tPwd, setTPwd] = useState("");
  const [tScoring, setTScoring] = useState("partial");
  const [tAttemptSel, setTAttemptSel] = useState("best");
  const [tPenalty, setTPenalty] = useState(0);
  const [tLeaderboard, setTLeaderboard] = useState(true);
  const [tSelectedProblems, setTSelectedProblems] = useState<string[]>([]);

  // Grading modal/panel state
  const [activeSub, setActiveSub] = useState<any>(null);
  const [overrideScore, setOverrideScore] = useState<string>("");
  const [overrideReason, setOverrideReason] = useState<string>("");
  const [teacherFeedback, setTeacherFeedback] = useState<string>("");

  async function loadBase() {
    try {
      const user = await apiFetch("/api/auth/me");
      if (user.role !== "teacher" && user.role !== "admin") {
        router.push("/login");
        return;
      }
      setMe(user);
      const [probs, tsts] = await Promise.all([apiFetch("/api/problems"), apiFetch("/api/tests")]);
      setProblems(probs);
      setTests(tsts);
      if (tsts.length > 0 && !selectedTestId) {
        setSelectedTestId(tsts[0].id);
      }
    } catch {
      router.push("/login");
    }
  }

  async function loadTestDetails(tid: string) {
    if (!tid) return;
    const [subs, drs, ints, ana] = await Promise.all([
      apiFetch(`/api/tests/${tid}/submissions`),
      apiFetch(`/api/tests/${tid}/drafts`),
      apiFetch(`/api/tests/${tid}/integrity-events`),
      apiFetch(`/api/tests/${tid}/analytics`),
    ]);
    setSubmissions(subs);
    setDrafts(drs);
    setIntegrity(ints);
    setAnalytics(ana);
  }

  useEffect(() => {
    loadBase();
  }, []);

  useEffect(() => {
    if (selectedTestId && tab === "grading") {
      loadTestDetails(selectedTestId);
    }
  }, [selectedTestId, tab]);

  async function handleCreateProblem(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      const created = await apiFetch("/api/problems", {
        method: "POST",
        body: JSON.stringify({
          title: pTitle,
          statement_md: pStatement,
          difficulty: pDiff,
          output_mode: pOutputMode,
          execution_weight_pct: pExecPct,
          ai_weight_pct: 100 - pExecPct,
          reference_solution_lang: pRefLang,
          reference_solution_code: pRefCode,
          starter_code: {
            python: "# Write your Python solution\n",
            cpp: "#include <iostream>\nusing namespace std;\nint main(){return 0;}\n",
            c: "#include <stdio.h>\nint main(){return 0;}\n",
            java: "public class Main { public static void main(String[] args){} }\n",
            javascript: "const fs = require('fs');\n",
          },
          test_cases: [],
        }),
      });
      setPTitle("");
      setPStatement("");
      setSelectedProblem(created);
      setMsg("Problem created as draft. Upload/add >=2 public & >=8 hidden test cases, verify reference, then publish.");
      await loadBase();
    } catch (ex: any) {
      setErr(ex.message);
    }
  }

  async function openProblem(id: string) {
    const p = await apiFetch(`/api/problems/${id}`);
    setSelectedProblem(p);
    setAiProposals([]);
  }

  async function handleBulkCases(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file || !selectedProblem) return;
    setErr("");
    setMsg("");
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await apiFetch(`/api/problems/${selectedProblem.id}/test-cases/bulk-upload`, {
        method: "POST",
        body: fd,
      });
      setSelectedProblem(res.problem);
      setMsg(`Uploaded ${res.added} test cases.`);
      await loadBase();
    } catch (ex: any) {
      setErr(ex.message);
    }
  }

  async function handleVerifyReference() {
    if (!selectedProblem) return;
    setErr("");
    setMsg("");
    try {
      const res = await apiFetch(`/api/problems/${selectedProblem.id}/verify-reference`, { method: "POST" });
      await openProblem(selectedProblem.id);
      if (res.verified) setMsg("Reference solution passed ALL test cases!");
      else setErr("Reference solution did not pass all test cases.");
    } catch (ex: any) {
      setErr(ex.message);
    }
  }

  async function handlePublishProblem() {
    if (!selectedProblem) return;
    setErr("");
    setMsg("");
    try {
      const updated = await apiFetch(`/api/problems/${selectedProblem.id}/publish`, { method: "POST" });
      setSelectedProblem(updated);
      setMsg("Problem published!");
      await loadBase();
    } catch (ex: any) {
      setErr(ex.message);
    }
  }

  async function handleSuggestAiCases() {
    if (!selectedProblem) return;
    setErr("");
    try {
      const res = await apiFetch(`/api/problems/${selectedProblem.id}/ai-suggest-tests`, {
        method: "POST",
        body: JSON.stringify({ count: 3 }),
      });
      setAiProposals(res.proposals || []);
    } catch (ex: any) {
      setErr(ex.message);
    }
  }

  async function handleApproveProposals() {
    if (!selectedProblem || aiProposals.length === 0) return;
    const res = await apiFetch(`/api/problems/${selectedProblem.id}/approve-suggested-tests`, {
      method: "POST",
      body: JSON.stringify({ cases: aiProposals }),
    });
    setSelectedProblem(res.problem);
    setAiProposals([]);
    setMsg(`Approved ${res.added} AI edge-case tests.`);
  }

  async function handleCreateTest(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    if (tSelectedProblems.length === 0) {
      setErr("Select at least one problem from the question bank.");
      return;
    }
    const now = new Date();
    const end = new Date(now.getTime() + 7 * 24 * 3600 * 1000);
    try {
      const created = await apiFetch("/api/tests", {
        method: "POST",
        body: JSON.stringify({
          title: tTitle,
          description: "Assessment created from Question Bank",
          start_time: now.toISOString(),
          end_time: end.toISOString(),
          duration_minutes: tDuration,
          allowed_languages: ["python", "cpp", "c", "java", "javascript"],
          submission_limit: 10,
          scoring_mode: tScoring,
          attempt_selection: tAttemptSel,
          wrong_attempt_penalty: tPenalty,
          access_code: tCode || undefined,
          access_password: tPwd || undefined,
          leaderboard_enabled: tLeaderboard,
          problems: tSelectedProblems.map((pid, idx) => ({ problem_id: pid, order_index: idx })),
        }),
      });
      setTTitle("");
      setTCode("");
      setTPwd("");
      setMsg(`Test created! Access Code: ${created.access_code}`);
      setSelectedTestId(created.id);
      await loadBase();
    } catch (ex: any) {
      setErr(ex.message);
    }
  }

  async function handleReleaseResults() {
    if (!selectedTestId) return;
    await apiFetch(`/api/tests/${selectedTestId}/release-results`, { method: "POST" });
    setMsg("Results released and student notification emails queued.");
    await loadBase();
    await loadTestDetails(selectedTestId);
  }

  async function handleRejudge(subId: string) {
    await apiFetch(`/api/submissions/${subId}/rejudge`, { method: "POST" });
    setMsg("Submission queued for rejudge.");
    await loadTestDetails(selectedTestId);
  }

  async function handleSaveOverride(e: React.FormEvent) {
    e.preventDefault();
    if (!activeSub) return;
    await apiFetch(`/api/submissions/${activeSub.id}/grade`, {
      method: "PATCH",
      body: JSON.stringify({
        override_score: overrideScore === "" ? null : Number(overrideScore),
        override_reason: overrideReason,
        teacher_feedback: teacherFeedback,
      }),
    });
    setMsg("Grade override & feedback saved.");
    setActiveSub(null);
    await loadTestDetails(selectedTestId);
  }

  async function handleExportCsv() {
    const token = getStoredToken();
    const res = await fetch(`${API_URL}/api/tests/${selectedTestId}/export-csv`, {
      credentials: "include",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    const text = await res.text();
    const blob = new Blob([text], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `test-${selectedTestId}-results.csv`;
    a.click();
  }

  if (!me) return <div className="p-8 text-slate-400">Loading Judge Workspace...</div>;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900 px-6 py-4 flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-emerald-400">Teacher / Judge Workspace</h1>
          <p className="text-xs text-slate-400">{me.name} ({me.email})</p>
        </div>
        <div className="flex items-center gap-3">
          {(["problems", "tests", "grading"] as const).map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`px-3 py-1.5 rounded-lg text-sm font-medium capitalize ${
                tab === t ? "bg-emerald-600 text-white" : "bg-slate-800 text-slate-300"
              }`}
            >
              {t === "problems" ? "Question Bank" : t === "tests" ? "Tests" : "Grading & Analytics"}
            </button>
          ))}
          <button
            onClick={async () => {
              await logoutUser();
              router.push("/login");
            }}
            className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-red-600/80 text-sm"
          >
            Logout
          </button>
        </div>
      </header>

      <main className="max-w-7xl mx-auto p-6 space-y-6">
        {msg && <div className="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/40 text-emerald-300 text-sm">{msg}</div>}
        {err && <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/40 text-red-300 text-sm">{err}</div>}

        {tab === "problems" && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4">
              <h2 className="font-semibold text-lg">New Problem</h2>
              <form onSubmit={handleCreateProblem} className="space-y-3">
                <input
                  required
                  placeholder="Problem Title"
                  value={pTitle}
                  onChange={(e) => setPTitle(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                />
                <textarea
                  required
                  rows={4}
                  placeholder="Markdown statement..."
                  value={pStatement}
                  onChange={(e) => setPStatement(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                />
                <div className="grid grid-cols-2 gap-2">
                  <select value={pDiff} onChange={(e) => setPDiff(e.target.value)} className="px-2 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm">
                    <option value="easy">Easy</option>
                    <option value="medium">Medium</option>
                    <option value="hard">Hard</option>
                  </select>
                  <select value={pOutputMode} onChange={(e) => setPOutputMode(e.target.value)} className="px-2 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm">
                    <option value="ignore_trailing_whitespace">Ignore Trailing WS</option>
                    <option value="exact">Exact</option>
                    <option value="token_by_token">Token by Token</option>
                    <option value="float_tolerance">Float Tolerance</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Execution Weight % (100 turns AI off)</label>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    value={pExecPct}
                    onChange={(e) => setPExecPct(Number(e.target.value))}
                    className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Reference Solution ({pRefLang})</label>
                  <select value={pRefLang} onChange={(e) => setPRefLang(e.target.value)} className="w-full mb-2 px-2 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs">
                    <option value="python">Python</option>
                    <option value="cpp">C++</option>
                    <option value="c">C</option>
                    <option value="java">Java</option>
                    <option value="javascript">JavaScript</option>
                  </select>
                  <textarea
                    rows={4}
                    value={pRefCode}
                    onChange={(e) => setPRefCode(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-xs font-mono"
                  />
                </div>
                <button type="submit" className="w-full py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-sm font-semibold">
                  Create Draft Problem
                </button>
              </form>
            </div>

            <div className="lg:col-span-2 space-y-6">
              <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                <h2 className="font-semibold text-lg mb-3">Question Bank ({problems.length})</h2>
                <div className="space-y-2 max-h-72 overflow-y-auto">
                  {problems.map((p) => (
                    <div
                      key={p.id}
                      onClick={() => openProblem(p.id)}
                      className={`p-3 rounded-lg border cursor-pointer flex items-center justify-between ${
                        selectedProblem?.id === p.id ? "border-emerald-500 bg-emerald-500/10" : "border-slate-800 bg-slate-950 hover:border-slate-700"
                      }`}
                    >
                      <div>
                        <div className="font-medium text-sm">{p.title}</div>
                        <div className="text-xs text-slate-400">
                          {p.difficulty} · {p.public_test_count} public / {p.hidden_test_count} hidden · {p.execution_weight_pct}/{p.ai_weight_pct} Exec/AI
                        </div>
                      </div>
                      <span className="px-2 py-0.5 rounded bg-slate-800 text-xs uppercase">{p.status}</span>
                    </div>
                  ))}
                </div>
              </div>

              {selectedProblem && (
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h3 className="font-bold text-lg">{selectedProblem.title}</h3>
                      <p className="text-xs text-slate-400">
                        Reference Verified: {selectedProblem.reference_verified ? "Yes" : "No"} · Status: {selectedProblem.status}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <button onClick={handleVerifyReference} className="px-3 py-1.5 rounded bg-indigo-600 text-xs font-semibold">
                        Verify Reference
                      </button>
                      <button onClick={handleSuggestAiCases} className="px-3 py-1.5 rounded bg-purple-600 text-xs font-semibold">
                        AI Suggest Edge Cases
                      </button>
                      <button onClick={handlePublishProblem} className="px-3 py-1.5 rounded bg-emerald-600 text-xs font-semibold">
                        Publish Problem
                      </button>
                    </div>
                  </div>

                  <div className="flex items-center gap-3 text-xs">
                    <span className="text-slate-400">Bulk Upload Test Cases (.zip / .json / .csv):</span>
                    <input type="file" accept=".zip,.json,.csv" onChange={handleBulkCases} />
                  </div>

                  {aiProposals.length > 0 && (
                    <div className="p-3 rounded-lg bg-purple-950/30 border border-purple-500/40 space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-semibold text-purple-300">AI Proposed Edge Cases (expected outputs verified via reference solution)</span>
                        <button onClick={handleApproveProposals} className="px-3 py-1 rounded bg-purple-600 text-xs">
                          Approve All
                        </button>
                      </div>
                      {aiProposals.map((pr, idx) => (
                        <div key={idx} className="text-xs font-mono bg-slate-950 p-2 rounded">
                          In: {pr.stdin_text} | Expected: {pr.expected_output} ({pr.notes})
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        )}

        {tab === "tests" && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <form onSubmit={handleCreateTest} className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4">
              <h2 className="font-semibold text-lg">Create Coding Test</h2>
              <input
                required
                placeholder="Test Title"
                value={tTitle}
                onChange={(e) => setTTitle(e.target.value)}
                className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
              />
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Duration (minutes)</label>
                  <input
                    type="number"
                    value={tDuration}
                    onChange={(e) => setTDuration(Number(e.target.value))}
                    className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Access Code (optional)</label>
                  <input
                    placeholder="e.g. CS202-MID"
                    value={tCode}
                    onChange={(e) => setTCode(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Join Password (optional)</label>
                  <input
                    type="password"
                    value={tPwd}
                    onChange={(e) => setTPwd(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Scoring Mode</label>
                  <select value={tScoring} onChange={(e) => setTScoring(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm">
                    <option value="partial">Partial</option>
                    <option value="all_or_nothing">All or Nothing</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Attempt Selection</label>
                  <select value={tAttemptSel} onChange={(e) => setTAttemptSel(e.target.value)} className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm">
                    <option value="best">Best Attempt</option>
                    <option value="last">Last Attempt</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs text-slate-400 mb-1">Wrong Attempt Penalty</label>
                  <input
                    type="number"
                    step="0.5"
                    value={tPenalty}
                    onChange={(e) => setTPenalty(Number(e.target.value))}
                    className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                  />
                </div>
              </div>

              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={tLeaderboard} onChange={(e) => setTLeaderboard(e.target.checked)} />
                Enable Leaderboard after release
              </label>

              <div>
                <label className="block text-xs text-slate-400 mb-2">Select Problems from Bank</label>
                <div className="max-h-48 overflow-y-auto space-y-1.5 border border-slate-800 rounded-lg p-2 bg-slate-950">
                  {problems.map((p) => (
                    <label key={p.id} className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={tSelectedProblems.includes(p.id)}
                        onChange={(e) => {
                          if (e.target.checked) setTSelectedProblems([...tSelectedProblems, p.id]);
                          else setTSelectedProblems(tSelectedProblems.filter((x) => x !== p.id));
                        }}
                      />
                      <span>{p.title}</span>
                      <span className="text-xs text-slate-500">({p.status})</span>
                    </label>
                  ))}
                </div>
              </div>

              <button type="submit" className="w-full py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-sm font-semibold">
                Create Test
              </button>
            </form>

            <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-3">
              <h2 className="font-semibold text-lg">Existing Tests ({tests.length})</h2>
              {tests.map((t) => (
                <div key={t.id} className="p-4 rounded-lg bg-slate-950 border border-slate-800 space-y-2">
                  <div className="flex items-center justify-between">
                    <div className="font-semibold">{t.title}</div>
                    <span className="font-mono text-xs px-2 py-0.5 rounded bg-indigo-500/20 text-indigo-300">{t.access_code}</span>
                  </div>
                  <div className="text-xs text-slate-400">
                    Duration: {t.duration_minutes}m · {t.scoring_mode} · Results Released: {t.results_released ? "Yes" : "No"}
                  </div>
                  <button
                    onClick={() => {
                      setSelectedTestId(t.id);
                      setTab("grading");
                    }}
                    className="text-xs text-emerald-400 hover:underline"
                  >
                    Open Submissions &amp; Grading →
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}

        {tab === "grading" && (
          <div className="space-y-6">
            <div className="flex flex-wrap items-center justify-between gap-3 bg-slate-900 border border-slate-800 rounded-xl p-4">
              <div className="flex items-center gap-3">
                <label className="text-sm text-slate-400">Test:</label>
                <select
                  value={selectedTestId}
                  onChange={(e) => setSelectedTestId(e.target.value)}
                  className="px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                >
                  {tests.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.title} ({t.access_code})
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex gap-2">
                <button onClick={() => loadTestDetails(selectedTestId)} className="px-3 py-1.5 rounded-lg bg-slate-800 text-xs">
                  Refresh
                </button>
                <button onClick={handleExportCsv} className="px-3 py-1.5 rounded-lg bg-indigo-600 text-xs font-semibold">
                  Export CSV
                </button>
                <button onClick={handleReleaseResults} className="px-3 py-1.5 rounded-lg bg-emerald-600 text-xs font-semibold">
                  Release Results
                </button>
              </div>
            </div>

            {analytics && (
              <div className="grid grid-cols-2 md:grid-cols-5 gap-4">
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
                  <div className="text-xs text-slate-400">Acceptance Rate</div>
                  <div className="text-2xl font-bold">{analytics.acceptance_rate_pct}%</div>
                </div>
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
                  <div className="text-xs text-slate-400">Average Score</div>
                  <div className="text-2xl font-bold">{analytics.average_score}</div>
                </div>
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
                  <div className="text-xs text-slate-400">Disagreements Flagged</div>
                  <div className="text-2xl font-bold text-amber-400">{analytics.disagreement_count}</div>
                </div>
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
                  <div className="text-xs text-slate-400">Total Submissions</div>
                  <div className="text-2xl font-bold">{analytics.total_submissions}</div>
                </div>
                <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
                  <div className="text-xs text-slate-400">Verdicts</div>
                  <div className="text-xs mt-1 text-slate-300">{JSON.stringify(analytics.common_verdicts)}</div>
                </div>
              </div>
            )}

            <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 overflow-x-auto">
              <h2 className="font-semibold text-lg mb-3">Submissions ({submissions.length})</h2>
              <table className="w-full text-xs text-left">
                <thead className="text-slate-400 border-b border-slate-800">
                  <tr>
                    <th className="py-2">Student</th>
                    <th>Problem</th>
                    <th>Lang</th>
                    <th>Verdict</th>
                    <th>Tests</th>
                    <th>Exec / AI / Final</th>
                    <th>Flags</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800">
                  {submissions.map((s) => (
                    <tr key={s.id}>
                      <td className="py-2">{s.student_name}</td>
                      <td>{s.problem_title}</td>
                      <td>{s.language}</td>
                      <td className={s.verdict === "Accepted" ? "text-emerald-400 font-semibold" : "text-amber-300"}>{s.verdict}</td>
                      <td>{s.passed_count}/{s.total_count}</td>
                      <td>
                        {s.execution_score} / {s.ai_score ?? "-"} /{" "}
                        <span className="font-bold text-white">{s.override_score ?? s.final_score}</span>
                      </td>
                      <td>
                        {s.disagreement_flagged && (
                          <span className="px-2 py-0.5 rounded bg-red-500/20 text-red-300">Review</span>
                        )}
                      </td>
                      <td className="space-x-2">
                        <button
                          onClick={() => {
                            setActiveSub(s);
                            setOverrideScore(s.override_score !== null ? String(s.override_score) : "");
                            setOverrideReason(s.override_reason || "");
                            setTeacherFeedback(s.teacher_feedback || "");
                          }}
                          className="text-indigo-400 hover:underline"
                        >
                          Inspect / Override
                        </button>
                        <button onClick={() => handleRejudge(s.id)} className="text-emerald-400 hover:underline">
                          Rejudge
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                <h3 className="font-semibold mb-2">Unsubmitted Drafts ({drafts.length})</h3>
                <div className="space-y-2 max-h-60 overflow-y-auto text-xs">
                  {drafts.map((d) => (
                    <div key={d.id} className="p-2 rounded bg-slate-950 border border-slate-800">
                      <div className="font-semibold">{d.student_name} — {d.problem_title} ({d.language})</div>
                      <pre className="mt-1 text-slate-400 overflow-x-auto">{d.code.slice(0, 200)}</pre>
                    </div>
                  ))}
                </div>
              </div>

              <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
                <h3 className="font-semibold mb-2">Integrity Events ({integrity.length})</h3>
                <div className="space-y-1.5 max-h-60 overflow-y-auto text-xs">
                  {integrity.map((ev) => (
                    <div key={ev.id} className="flex justify-between p-2 rounded bg-slate-950 border border-slate-800">
                      <span>{ev.student_name}: <strong className="text-amber-300">{ev.event_type}</strong></span>
                      <span className="text-slate-500">{new Date(ev.created_at).toLocaleTimeString()}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {activeSub && (
              <div className="fixed inset-0 bg-black/70 flex items-center justify-center p-4 z-50">
                <div className="bg-slate-900 border border-slate-700 rounded-2xl max-w-3xl w-full max-h-[90vh] overflow-y-auto p-6 space-y-4">
                  <div className="flex justify-between items-center">
                    <h3 className="text-lg font-bold">{activeSub.student_name} — {activeSub.problem_title}</h3>
                    <button onClick={() => setActiveSub(null)} className="text-slate-400 hover:text-white">✕</button>
                  </div>
                  <pre className="p-3 rounded-lg bg-slate-950 border border-slate-800 text-xs overflow-x-auto">{activeSub.code}</pre>
                  {activeSub.ai_assessment && (
                    <div className="p-3 rounded-lg bg-indigo-950/30 border border-indigo-500/30 text-xs space-y-1">
                      <div><strong>AI Assessment:</strong> {activeSub.ai_assessment.assessment} (Score: {activeSub.ai_assessment.score}, Confidence: {activeSub.ai_assessment.confidence})</div>
                      <div><strong>Complexity:</strong> Time {activeSub.ai_assessment.time_complexity} · Space {activeSub.ai_assessment.space_complexity} · Readability: {activeSub.ai_assessment.readability}</div>
                      <div><strong>Reasoning:</strong> {activeSub.ai_assessment.reasoning}</div>
                      {activeSub.disagreement_reason && <div className="text-red-300"><strong>Flag:</strong> {activeSub.disagreement_reason}</div>}
                    </div>
                  )}
                  <form onSubmit={handleSaveOverride} className="space-y-3">
                    <input
                      type="number"
                      step="0.5"
                      placeholder="Override Score (leave blank to clear)"
                      value={overrideScore}
                      onChange={(e) => setOverrideScore(e.target.value)}
                      className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                    />
                    <input
                      placeholder="Override Reason"
                      value={overrideReason}
                      onChange={(e) => setOverrideReason(e.target.value)}
                      className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                    />
                    <textarea
                      rows={3}
                      placeholder="Teacher Feedback for Student"
                      value={teacherFeedback}
                      onChange={(e) => setTeacherFeedback(e.target.value)}
                      className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                    />
                    <button type="submit" className="px-4 py-2 rounded-lg bg-emerald-600 text-sm font-semibold">
                      Save Grade &amp; Feedback
                    </button>
                  </form>
                </div>
              </div>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
