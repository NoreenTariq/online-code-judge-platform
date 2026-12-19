"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { apiFetch } from "@/lib/api";

function VerifyEmailInner() {
  const params = useSearchParams();
  const token = params.get("token") || "";
  const [status, setStatus] = useState("Verifying...");

  useEffect(() => {
    if (!token) {
      setStatus("Missing verification token.");
      return;
    }
    apiFetch("/api/auth/verify-email", {
      method: "POST",
      body: JSON.stringify({ token }),
    })
      .then((res) => setStatus(`Verified email: ${res.email}`))
      .catch((err) => setStatus(`Verification failed: ${err.message}`));
  }, [token]);

  return (
    <div className="max-w-md w-full bg-slate-900 border border-slate-800 rounded-2xl p-8 text-center space-y-4">
      <h1 className="text-xl font-bold text-white">Email Verification</h1>
      <p className="text-slate-300">{status}</p>
      <Link href="/login" className="inline-block px-4 py-2 rounded-lg bg-indigo-600 text-white text-sm">
        Continue to Login
      </Link>
    </div>
  );
}

export default function VerifyEmailPage() {
  return (
    <main className="min-h-screen flex items-center justify-center p-6 bg-slate-950">
      <Suspense fallback={<div className="text-slate-400">Loading...</div>}>
        <VerifyEmailInner />
      </Suspense>
    </main>
  );
}
