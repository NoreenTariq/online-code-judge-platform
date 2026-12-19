"use client";

import { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { apiFetch } from "@/lib/api";

function ResetPasswordInner() {
  const params = useSearchParams();
  const [token, setToken] = useState(params.get("token") || "");
  const [newPassword, setNewPassword] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      await apiFetch("/api/auth/reset-password", {
        method: "POST",
        body: JSON.stringify({ token, new_password: newPassword }),
      });
      setMsg("Password updated successfully. You can now log in.");
    } catch (err: any) {
      setError(err.message || "Reset failed");
    }
  }

  return (
    <div className="max-w-md w-full bg-slate-900 border border-slate-800 rounded-2xl p-8 space-y-5">
      <h1 className="text-2xl font-bold text-white">Reset Password</h1>
      {msg && <div className="p-3 rounded-lg bg-emerald-500/10 border border-emerald-500/40 text-emerald-300 text-sm">{msg}</div>}
      {error && <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/40 text-red-300 text-sm">{error}</div>}
      <form onSubmit={handleSubmit} className="space-y-4">
        <input
          type="text"
          required
          placeholder="Reset token"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-white"
        />
        <input
          type="password"
          required
          minLength={8}
          placeholder="New password (min 8 chars)"
          value={newPassword}
          onChange={(e) => setNewPassword(e.target.value)}
          className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-white"
        />
        <button type="submit" className="w-full py-2.5 rounded-lg bg-indigo-600 text-white font-semibold">
          Reset Password
        </button>
      </form>
      <Link href="/login" className="block text-center text-sm text-slate-400 hover:underline">
        Back to Login
      </Link>
    </div>
  );
}

export default function ResetPasswordPage() {
  return (
    <main className="min-h-screen flex items-center justify-center p-6 bg-slate-950">
      <Suspense fallback={<div className="text-slate-400">Loading...</div>}>
        <ResetPasswordInner />
      </Suspense>
    </main>
  );
}
