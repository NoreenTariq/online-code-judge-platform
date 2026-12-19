"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { apiFetch, logoutUser } from "@/lib/api";

export default function StudentDashboard() {
  const router = useRouter();
  const [me, setMe] = useState<any>(null);
  const [tests, setTests] = useState<any[]>([]);
  const [accessCode, setAccessCode] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");

  async function loadAll() {
    try {
      const u = await apiFetch("/api/auth/me");
      if (u.role !== "student") {
        router.push("/login");
        return;
      }
      setMe(u);
      const t = await apiFetch("/api/student/tests");
      setTests(t);
    } catch {
      router.push("/login");
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function handleJoin(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    try {
      const res = await apiFetch("/api/student/tests/join", {
        method: "POST",
        body: JSON.stringify({ access_code: accessCode, password: password || undefined }),
      });
      router.push(`/student/tests/${res.test_id}`);
    } catch (ex: any) {
      setErr(ex.message);
    }
  }

  if (!me) return <div className="p-8 text-slate-400">Loading Student Portal...</div>;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900 px-6 py-4 flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-indigo-400">Student Portal</h1>
          <p className="text-xs text-slate-400">{me.name} ({me.email})</p>
        </div>
        <button
          onClick={async () => {
            await logoutUser();
            router.push("/login");
          }}
          className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-red-600/80 text-sm"
        >
          Logout
        </button>
      </header>

      <main className="max-w-5xl mx-auto p-6 space-y-8">
        <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6 space-y-4">
          <h2 className="text-lg font-semibold">Join Test with Access Code</h2>
          {err && <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/40 text-red-300 text-sm">{err}</div>}
          <form onSubmit={handleJoin} className="flex flex-wrap gap-3">
            <input
              required
              placeholder="Access Code (e.g. OCJ-DEMO26)"
              value={accessCode}
              onChange={(e) => setAccessCode(e.target.value)}
              className="flex-1 min-w-[200px] px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm uppercase"
            />
            <input
              type="password"
              placeholder="Test Password (if required)"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="flex-1 min-w-[180px] px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
            />
            <button type="submit" className="px-6 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-sm font-semibold">
              Join &amp; Start
            </button>
          </form>
        </div>

        <div className="space-y-3">
          <h2 className="text-lg font-semibold">My Assessments ({tests.length})</h2>
          {tests.length === 0 ? (
            <div className="p-6 rounded-xl bg-slate-900 border border-slate-800 text-slate-400 text-sm">
              No tests joined yet. Enter an access code above (try <code className="text-indigo-300">OCJ-DEMO26</code> in demo mode).
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {tests.map((t) => (
                <div key={t.test_id} className="p-5 rounded-xl bg-slate-900 border border-slate-800 space-y-3">
                  <div className="flex items-center justify-between">
                    <h3 className="font-semibold text-white">{t.title}</h3>
                    <span className="text-xs font-mono px-2 py-0.5 rounded bg-slate-800">{t.access_code}</span>
                  </div>
                  <div className="text-xs text-slate-400">
                    Duration: {t.duration_minutes}m · Remaining: {Math.floor(t.remaining_seconds / 60)}m {t.remaining_seconds % 60}s
                  </div>
                  <div className="flex items-center justify-between pt-2">
                    <span className="text-xs text-emerald-400">
                      {t.results_released ? "Results Released" : t.submitted_at ? "Submitted" : "In Progress"}
                    </span>
                    <Link
                      href={`/student/tests/${t.test_id}`}
                      className="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs font-semibold"
                    >
                      Open Solve View
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
