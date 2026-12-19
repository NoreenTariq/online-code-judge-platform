import Link from "next/link";
import { Code2, ShieldCheck, GraduationCap, Gavel } from "lucide-react";

export default function HomePage() {
  return (
    <main className="min-h-screen flex flex-col items-center justify-center p-6 bg-gradient-to-br from-slate-950 via-slate-900 to-indigo-950">
      <div className="max-w-4xl w-full space-y-10 text-center">
        <div className="space-y-4">
          <div className="inline-flex items-center gap-2 px-4 py-1.5 rounded-full bg-indigo-500/10 border border-indigo-400/30 text-indigo-300 text-sm font-medium">
            <Code2 className="w-4 h-4" />
            Sandboxed Online Code Judge Platform
          </div>
          <h1 className="text-4xl md:text-5xl font-bold tracking-tight text-white">
            Automated Execution, Fair Grading &amp; AI Assessment
          </h1>
          <p className="text-slate-300 max-w-2xl mx-auto text-lg">
            Isolated per-run containers for Python, C++, C, Java, and JavaScript with live WebSocket verdicts,
            proctored integrity monitoring, and transparent AI-assisted evaluation.
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 text-left">
          <Link
            href="/login"
            className="group p-6 rounded-2xl bg-slate-900/80 border border-slate-800 hover:border-indigo-500/60 transition"
          >
            <GraduationCap className="w-8 h-8 text-indigo-400 mb-3" />
            <h2 className="text-xl font-semibold text-white group-hover:text-indigo-300">Student Portal</h2>
            <p className="text-sm text-slate-400 mt-1">
              Join assessments with an access code, write code in Monaco Editor, run public tests, and track live verdicts.
            </p>
          </Link>

          <Link
            href="/login"
            className="group p-6 rounded-2xl bg-slate-900/80 border border-slate-800 hover:border-emerald-500/60 transition"
          >
            <Gavel className="w-8 h-8 text-emerald-400 mb-3" />
            <h2 className="text-xl font-semibold text-white group-hover:text-emerald-300">Teacher / Judge</h2>
            <p className="text-sm text-slate-400 mt-1">
              Author problems, verify reference solutions, configure tests, inspect AI reviews, override marks, and release results.
            </p>
          </Link>

          <Link
            href="/admin-login"
            className="group p-6 rounded-2xl bg-slate-900/80 border border-slate-800 hover:border-amber-500/60 transition"
          >
            <ShieldCheck className="w-8 h-8 text-amber-400 mb-3" />
            <h2 className="text-xl font-semibold text-white group-hover:text-amber-300">Admin Console</h2>
            <p className="text-sm text-slate-400 mt-1">
              Separate admin authentication for user management, CSV import, language limits, AI controls, and audit logs.
            </p>
          </Link>
        </div>

        <div className="flex flex-wrap items-center justify-center gap-4">
          <Link
            href="/login"
            className="px-6 py-3 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white font-semibold transition"
          >
            Sign In
          </Link>
          <Link
            href="/register"
            className="px-6 py-3 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-100 font-semibold border border-slate-700 transition"
          >
            Student Register
          </Link>
        </div>
      </div>
    </main>
  );
}
