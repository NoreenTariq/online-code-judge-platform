"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import dynamic from "next/dynamic";
import ReactMarkdown from "react-markdown";
import { apiFetch, getStoredToken, WS_URL } from "@/lib/api";

const MonacoEditor = dynamic(() => import("@monaco-editor/react"), { ssr: false });

const MONACO_LANG_MAP: Record<string, string> = {
  python: "python",
  cpp: "cpp",
  c: "c",
  java: "java",
  javascript: "javascript",
};

export default function SolveViewPage() {
  const params = useParams<{ id: string }>();
  const testId = params.id;
  const router = useRouter();

  const [data, setData] = useState<any>(null);
  const [selectedProbIdx, setSelectedProbIdx] = useState(0);
  const [language, setLanguage] = useState("python");
  const [code, setCode] = useState("");
  const [customInput, setCustomInput] = useState("");
  const [useCustomInput, setUseCustomInput] = useState(false);
  const [leftTab, setLeftTab] = useState<"statement" | "history" | "results">("statement");

  const [remainingSec, setRemainingSec] = useState<number>(0);
  const [running, setRunning] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [runResult, setRunResult] = useState<any>(null);
  const [liveSub, setLiveSub] = useState<any>(null);
  const [history, setHistory] = useState<any[]>([]);
  const [resultsData, setResultsData] = useState<any>(null);
  const [leaderboard, setLeaderboard] = useState<any>(null);
  const [autosaveStatus, setAutosaveStatus] = useState("Saved");
  const [err, setErr] = useState("");

  const autoSubmittedRef = useRef(false);
  const saveTimerRef = useRef<any>(null);

  const loadSolveView = useCallback(async () => {
    try {
      const res = await apiFetch(`/api/student/tests/${testId}`);
      setData(res);
      setRemainingSec(res.remaining_seconds);
      if (res.test?.allowed_languages?.length && !res.test.allowed_languages.includes(language)) {
        setLanguage(res.test.allowed_languages[0]);
      }
      const prob = res.problems?.[selectedProbIdx];
      if (prob) {
        const lang = res.test.allowed_languages.includes(language) ? language : res.test.allowed_languages[0];
        const saved = prob.drafts?.[lang];
        setCode(saved !== undefined ? saved : prob.starter_code?.[lang] || "");
      }
      if (res.test?.results_released) {
        const r = await apiFetch(`/api/student/tests/${testId}/results`);
        setResultsData(r);
        if (res.test.leaderboard_enabled) {
          const lb = await apiFetch(`/api/student/tests/${testId}/leaderboard`);
          setLeaderboard(lb);
        }
      }
    } catch (ex: any) {
      setErr(ex.message);
    }
  }, [testId]);

  useEffect(() => {
    loadSolveView();
  }, [loadSolveView]);

  const currentProblem = data?.problems?.[selectedProbIdx];

  const loadHistory = useCallback(async () => {
    if (!currentProblem) return;
    try {
      const h = await apiFetch(`/api/submissions/mine?test_id=${testId}&problem_id=${currentProblem.id}`);
      setHistory(h);
    } catch {
      // ignore
    }
  }, [testId, currentProblem?.id]);

  useEffect(() => {
    if (currentProblem) {
      loadHistory();
    }
  }, [currentProblem?.id, loadHistory]);

  // Countdown timer + auto-submit on timeout
  useEffect(() => {
    if (!data || data.submitted_at) return;
    const timer = setInterval(() => {
      setRemainingSec((prev) => {
        if (prev <= 1) {
          if (!autoSubmittedRef.current) {
            autoSubmittedRef.current = true;
            apiFetch(`/api/student/tests/${testId}/finish`, { method: "POST" }).then(() => loadSolveView());
          }
          return 0;
        }
        return prev - 1;
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [data?.submitted_at, testId, loadSolveView]);

  // Integrity monitoring: tab switch, focus loss, paste, fullscreen exit
  useEffect(() => {
    if (!data || data.submitted_at) return;
    const sendIntegrity = (event_type: string, details = "") => {
      apiFetch(`/api/student/tests/${testId}/integrity`, {
        method: "POST",
        body: JSON.stringify({ event_type, details }),
      }).catch(() => {});
    };

    const onVis = () => {
      if (document.hidden) sendIntegrity("tab_switch", "Document hidden");
    };
    const onBlur = () => sendIntegrity("focus_loss", "Window lost focus");
    const onPaste = () => sendIntegrity("paste", "Clipboard paste in solve view");
    const onFs = () => {
      if (!document.fullscreenElement) sendIntegrity("fullscreen_exit", "Exited fullscreen");
    };

    document.addEventListener("visibilitychange", onVis);
    window.addEventListener("blur", onBlur);
    document.addEventListener("paste", onPaste);
    document.addEventListener("fullscreenchange", onFs);
    return () => {
      document.removeEventListener("visibilitychange", onVis);
      window.removeEventListener("blur", onBlur);
      document.removeEventListener("paste", onPaste);
      document.removeEventListener("fullscreenchange", onFs);
    };
  }, [data?.submitted_at, testId]);

  function handleCodeChange(val: string | undefined) {
    const next = val || "";
    setCode(next);
    if (!currentProblem || data?.submitted_at) return;
    setAutosaveStatus("Saving...");
    if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
    saveTimerRef.current = setTimeout(async () => {
      try {
        await apiFetch(`/api/student/tests/${testId}/drafts`, {
          method: "PUT",
          body: JSON.stringify({ problem_id: currentProblem.id, language, code: next }),
        });
        setAutosaveStatus("Saved");
      } catch {
        setAutosaveStatus("Save failed");
      }
    }, 800);
  }

  function handleSwitchProblem(idx: number) {
    setSelectedProbIdx(idx);
    setRunResult(null);
    setLiveSub(null);
    const p = data.problems[idx];
    const saved = p.drafts?.[language];
    setCode(saved !== undefined ? saved : p.starter_code?.[language] || "");
  }

  function handleSwitchLanguage(newLang: string) {
    setLanguage(newLang);
    if (!currentProblem) return;
    const saved = currentProblem.drafts?.[newLang];
    setCode(saved !== undefined ? saved : currentProblem.starter_code?.[newLang] || "");
  }

  async function handleRun() {
    if (!currentProblem) return;
    setErr("");
    setRunning(true);
    setRunResult(null);
    try {
      const res = await apiFetch("/api/submissions/run", {
        method: "POST",
        body: JSON.stringify({
          test_id: testId,
          problem_id: currentProblem.id,
          language,
          code,
          custom_input: useCustomInput ? customInput : null,
        }),
      });
      setRunResult(res);
    } catch (ex: any) {
      setErr(ex.message);
    } finally {
      setRunning(false);
    }
  }

  async function handleSubmit() {
    if (!currentProblem) return;
    setErr("");
    setSubmitting(true);
    try {
      const sub = await apiFetch("/api/submissions", {
        method: "POST",
        body: JSON.stringify({
          test_id: testId,
          problem_id: currentProblem.id,
          language,
          code,
        }),
      });
      setLiveSub(sub);

      const tok = getStoredToken();
      const ws = new WebSocket(`${WS_URL}/ws/submissions/${sub.id}${tok ? `?token=${encodeURIComponent(tok)}` : ""}`);
      ws.onmessage = (ev) => {
        const msg = JSON.parse(ev.data);
        setLiveSub(msg);
        if (msg.status === "finished" || msg.status === "internal_error") {
          setSubmitting(false);
          ws.close();
          loadSolveView();
          loadHistory();
        }
      };
      ws.onerror = () => {
        // Fallback polling if WS closes prematurely
        const poll = setInterval(async () => {
          try {
            const cur = await apiFetch(`/api/submissions/${sub.id}`);
            setLiveSub(cur);
            if (cur.status === "finished" || cur.status === "internal_error") {
              clearInterval(poll);
              setSubmitting(false);
              loadSolveView();
              loadHistory();
            }
          } catch {
            clearInterval(poll);
            setSubmitting(false);
          }
        }, 1200);
      };
    } catch (ex: any) {
      setErr(ex.message);
      setSubmitting(false);
    }
  }

  if (!data) return <div className="p-8 text-slate-400">Loading Solve View...</div>;

  const hh = String(Math.floor(remainingSec / 3600)).padStart(2, "0");
  const mm = String(Math.floor((remainingSec % 3600) / 60)).padStart(2, "0");
  const ss = String(remainingSec % 60).padStart(2, "0");

  return (
    <div className="h-screen flex flex-col bg-slate-950 text-slate-100 overflow-hidden">
      {/* Top Bar */}
      <header className="border-b border-slate-800 bg-slate-900 px-4 py-2.5 flex items-center justify-between gap-4 shrink-0">
        <div className="flex items-center gap-3">
          <button onClick={() => router.push("/student")} className="text-xs px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700">
            ← Tests
          </button>
          <span className="font-semibold text-sm">{data.test.title}</span>
          <span className="text-xs px-2 py-0.5 rounded bg-amber-500/15 border border-amber-500/30 text-amber-300">
            {data.monitoring_notice}
          </span>
        </div>

        <div className="flex items-center gap-3">
          <span className="text-xs text-slate-400">{autosaveStatus}</span>
          <div className="font-mono text-sm px-3 py-1 rounded bg-slate-950 border border-slate-700 text-indigo-300">
            {hh}:{mm}:{ss}
          </div>
          {!data.submitted_at && (
            <button
              onClick={async () => {
                if (!confirm("Finish and submit test now?")) return;
                await apiFetch(`/api/student/tests/${testId}/finish`, { method: "POST" });
                loadSolveView();
              }}
              className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold"
            >
              Finish Test
            </button>
          )}
        </div>
      </header>

      {/* Split Layout */}
      <div className="flex-1 flex flex-col lg:flex-row overflow-hidden">
        {/* Left Pane: Problem List + Statement + Public Examples + History + Results */}
        <div className="lg:w-1/2 border-r border-slate-800 flex flex-col overflow-hidden">
          <div className="border-b border-slate-800 bg-slate-900/60 px-4 py-2 flex flex-wrap gap-2">
            {data.problems.map((p: any, idx: number) => {
              const badge =
                p.status === "solved"
                  ? "bg-emerald-500/20 text-emerald-300"
                  : p.status === "attempted"
                  ? "bg-amber-500/20 text-amber-300"
                  : "bg-slate-800 text-slate-400";
              return (
                <button
                  key={p.id}
                  onClick={() => handleSwitchProblem(idx)}
                  className={`px-3 py-1 rounded-lg text-xs font-medium flex items-center gap-2 border ${
                    idx === selectedProbIdx ? "border-indigo-500 bg-indigo-500/15 text-white" : "border-slate-800 bg-slate-950 text-slate-300"
                  }`}
                >
                  <span>{idx + 1}. {p.title}</span>
                  <span className={`px-1.5 py-0.5 rounded text-[10px] ${badge}`}>
                    {p.status.replace("_", " ")}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="border-b border-slate-800 px-4 py-1.5 flex gap-3 text-xs">
            <button onClick={() => setLeftTab("statement")} className={leftTab === "statement" ? "text-indigo-400 font-semibold" : "text-slate-400"}>
              Problem &amp; Examples
            </button>
            <button onClick={() => setLeftTab("history")} className={leftTab === "history" ? "text-indigo-400 font-semibold" : "text-slate-400"}>
              Submission History ({history.length})
            </button>
            {data.test.results_released && (
              <button onClick={() => setLeftTab("results")} className={leftTab === "results" ? "text-emerald-400 font-semibold" : "text-slate-400"}>
                Results &amp; Leaderboard
              </button>
            )}
          </div>

          <div className="flex-1 overflow-y-auto p-5 space-y-4">
            {leftTab === "statement" && currentProblem && (
              <>
                <div className="flex items-center justify-between">
                  <h2 className="text-xl font-bold text-white">{currentProblem.title}</h2>
                  <span className="text-xs text-slate-400">
                    {currentProblem.difficulty} · {currentProblem.time_limit_ms}ms · {currentProblem.memory_limit_mb}MB · {currentProblem.max_marks} pts
                  </span>
                </div>
                <div className="prose prose-invert prose-sm max-w-none">
                  <ReactMarkdown>{currentProblem.statement_md}</ReactMarkdown>
                </div>
                {currentProblem.input_format && (
                  <div>
                    <h4 className="text-xs uppercase text-slate-400 font-semibold">Input Format</h4>
                    <p className="text-sm text-slate-300 whitespace-pre-wrap">{currentProblem.input_format}</p>
                  </div>
                )}
                {currentProblem.output_format && (
                  <div>
                    <h4 className="text-xs uppercase text-slate-400 font-semibold">Output Format</h4>
                    <p className="text-sm text-slate-300 whitespace-pre-wrap">{currentProblem.output_format}</p>
                  </div>
                )}
                {currentProblem.constraints_md && (
                  <div>
                    <h4 className="text-xs uppercase text-slate-400 font-semibold">Constraints</h4>
                    <p className="text-sm text-slate-300 whitespace-pre-wrap">{currentProblem.constraints_md}</p>
                  </div>
                )}

                <div className="space-y-3 pt-2">
                  <h4 className="text-xs uppercase text-slate-400 font-semibold">Public Examples</h4>
                  {currentProblem.public_test_cases.map((tc: any, i: number) => (
                    <div key={tc.id} className="grid grid-cols-2 gap-3 p-3 rounded-lg bg-slate-900 border border-slate-800 text-xs font-mono">
                      <div>
                        <div className="text-slate-400 mb-1">Example {i + 1} Input</div>
                        <pre className="whitespace-pre-wrap text-slate-200">{tc.stdin_text}</pre>
                      </div>
                      <div>
                        <div className="text-slate-400 mb-1">Expected Output</div>
                        <pre className="whitespace-pre-wrap text-emerald-300">{tc.expected_output}</pre>
                      </div>
                    </div>
                  ))}
                </div>
              </>
            )}

            {leftTab === "history" && (
              <div className="space-y-3">
                {history.map((h) => (
                  <div key={h.id} className="p-3 rounded-lg bg-slate-900 border border-slate-800 text-xs space-y-1">
                    <div className="flex justify-between">
                      <span className="font-semibold">Attempt #{h.attempt_number} ({h.language})</span>
                      <span className={h.verdict === "Accepted" ? "text-emerald-400 font-bold" : "text-amber-300"}>
                        {h.verdict} ({h.passed_count}/{h.total_count})
                      </span>
                    </div>
                    <div className="text-slate-400">
                      Time: {h.max_time_ms}ms · Memory: {h.max_memory_kb}KB · {new Date(h.created_at).toLocaleString()}
                    </div>
                    {h.teacher_feedback && <div className="text-indigo-300">Feedback: {h.teacher_feedback}</div>}
                  </div>
                ))}
              </div>
            )}

            {leftTab === "results" && resultsData && (
              <div className="space-y-4">
                <div className="p-4 rounded-xl bg-emerald-950/30 border border-emerald-500/40">
                  <div className="text-sm font-semibold text-emerald-300">
                    Total Score: {resultsData.summary?.total_score ?? 0} / {resultsData.summary?.max_total ?? 0}
                  </div>
                  <div className="text-xs text-slate-300 mt-1">
                    Rank: #{resultsData.summary?.rank ?? "-"} · Solved: {resultsData.summary?.solved_count ?? 0}
                  </div>
                </div>
                {leaderboard && (
                  <div>
                    <h4 className="font-semibold text-sm mb-2">Leaderboard</h4>
                    <table className="w-full text-xs text-left">
                      <thead className="text-slate-400 border-b border-slate-800">
                        <tr>
                          <th className="py-1.5">Rank</th>
                          <th>Student</th>
                          <th>Solved</th>
                          <th>Score</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800">
                        {leaderboard.leaderboard.map((row: any) => (
                          <tr key={row.rank} className={row.is_me ? "bg-indigo-500/15 font-semibold" : ""}>
                            <td className="py-1.5">#{row.rank}</td>
                            <td>{row.student_name}</td>
                            <td>{row.solved_count}</td>
                            <td>{row.total_score}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Right Pane: Monaco Editor + Run/Submit + Output Console */}
        <div className="lg:w-1/2 flex flex-col overflow-hidden">
          <div className="border-b border-slate-800 bg-slate-900 px-4 py-2 flex items-center justify-between">
            <select
              value={language}
              onChange={(e) => handleSwitchLanguage(e.target.value)}
              className="px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-xs"
            >
              {(data.test.allowed_languages || []).map((l: string) => (
                <option key={l} value={l}>{l}</option>
              ))}
            </select>

            <div className="flex items-center gap-2">
              <button
                onClick={handleRun}
                disabled={running || !!data.submitted_at}
                className="px-4 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-xs font-semibold"
              >
                {running ? "Running..." : "Run Public Tests"}
              </button>
              <button
                onClick={handleSubmit}
                disabled={submitting || !!data.submitted_at}
                className="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-xs font-semibold"
              >
                {submitting ? "Judging..." : "Submit"}
              </button>
            </div>
          </div>

          <div className="flex-1 min-h-[260px]">
            <MonacoEditor
              height="100%"
              theme="vs-dark"
              language={MONACO_LANG_MAP[language] || "python"}
              value={code}
              onChange={handleCodeChange}
              options={{ minimap: { enabled: false }, fontSize: 13, automaticLayout: true }}
            />
          </div>

          {/* Bottom Console */}
          <div className="h-56 border-t border-slate-800 bg-slate-900/90 overflow-y-auto p-3 space-y-2 text-xs">
            <div className="flex items-center justify-between">
              <label className="flex items-center gap-2 text-slate-300">
                <input type="checkbox" checked={useCustomInput} onChange={(e) => setUseCustomInput(e.target.checked)} />
                Include Custom Input
              </label>
              {liveSub && (
                <span className="px-2.5 py-0.5 rounded bg-indigo-500/20 text-indigo-300 font-semibold">
                  Status: {liveSub.status} · {liveSub.verdict} ({liveSub.passed_count}/{liveSub.total_count} passed)
                </span>
              )}
            </div>

            {useCustomInput && (
              <textarea
                rows={2}
                placeholder="Custom stdin..."
                value={customInput}
                onChange={(e) => setCustomInput(e.target.value)}
                className="w-full p-2 rounded bg-slate-950 border border-slate-700 font-mono"
              />
            )}

            {err && <div className="p-2 rounded bg-red-500/10 border border-red-500/40 text-red-300">{err}</div>}

            {runResult && (
              <div className="space-y-2">
                {!runResult.compiled && (
                  <pre className="p-2 rounded bg-red-950/40 text-red-300 whitespace-pre-wrap">{runResult.compile_error}</pre>
                )}
                {runResult.results?.map((r: any, idx: number) => (
                  <div key={idx} className="p-2 rounded bg-slate-950 border border-slate-800 space-y-1 font-mono">
                    <div className="flex justify-between">
                      <span className="font-semibold">Public Case #{idx + 1}</span>
                      <span className={r.verdict === "Accepted" ? "text-emerald-400" : "text-red-400"}>
                        {r.verdict} ({r.time_ms}ms, {r.memory_kb}KB)
                      </span>
                    </div>
                    <div className="text-slate-400">In: {JSON.stringify(r.input)} | Exp: {JSON.stringify(r.expected)} | Got: {JSON.stringify(r.actual)}</div>
                  </div>
                ))}
                {runResult.custom_result && (
                  <div className="p-2 rounded bg-slate-950 border border-indigo-500/30 font-mono">
                    <div>Custom Input Output ({runResult.custom_result.status}, {runResult.custom_result.time_ms}ms):</div>
                    <pre className="text-slate-200">{runResult.custom_result.actual}</pre>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
