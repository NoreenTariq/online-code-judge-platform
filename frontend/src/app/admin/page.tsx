"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { apiFetch, logoutUser } from "@/lib/api";

const ALL_LANGS = ["python", "cpp", "c", "java", "javascript"];

export default function AdminDashboard() {
  const router = useRouter();
  const [tab, setTab] = useState<"users" | "settings" | "monitor" | "audit">("users");
  const [me, setMe] = useState<any>(null);
  const [users, setUsers] = useState<any[]>([]);
  const [settings, setSettings] = useState<any>(null);
  const [monitor, setMonitor] = useState<any>(null);
  const [auditLogs, setAuditLogs] = useState<any[]>([]);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  // Create user form
  const [newName, setNewName] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newRole, setNewRole] = useState("student");
  const [newPassword, setNewPassword] = useState("");

  async function loadAll() {
    try {
      const user = await apiFetch("/api/auth/me");
      if (user.role !== "admin") {
        router.push("/admin-login");
        return;
      }
      setMe(user);
      const [u, s, m, a] = await Promise.all([
        apiFetch("/api/admin/users"),
        apiFetch("/api/admin/settings"),
        apiFetch("/api/admin/monitor"),
        apiFetch("/api/admin/audit-logs"),
      ]);
      setUsers(u);
      setSettings(s);
      setMonitor(m);
      setAuditLogs(a);
    } catch {
      router.push("/admin-login");
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function handleCreateUser(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      await apiFetch("/api/admin/users", {
        method: "POST",
        body: JSON.stringify({
          name: newName,
          email: newEmail,
          role: newRole,
          password: newPassword || undefined,
          is_verified: true,
        }),
      });
      setNewName("");
      setNewEmail("");
      setNewPassword("");
      setMsg("User created and welcome email queued.");
      await loadAll();
    } catch (e: any) {
      setErr(e.message);
    }
  }

  async function handleToggleActive(u: any) {
    await apiFetch(`/api/admin/users/${u.id}`, {
      method: "PATCH",
      body: JSON.stringify({ is_active: !u.is_active }),
    });
    await loadAll();
  }

  async function handleDeleteUser(id: string) {
    if (!confirm("Delete this user?")) return;
    await apiFetch(`/api/admin/users/${id}`, { method: "DELETE" });
    await loadAll();
  }

  async function handleCsvUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setErr("");
    setMsg("");
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await apiFetch("/api/admin/users/bulk-csv", { method: "POST", body: fd });
      setMsg(`CSV import finished: ${res.created} created, ${res.skipped} skipped.`);
      await loadAll();
    } catch (ex: any) {
      setErr(ex.message);
    }
  }

  async function handleSaveSettings(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      const updated = await apiFetch("/api/admin/settings", {
        method: "PATCH",
        body: JSON.stringify(settings),
      });
      setSettings(updated);
      setMsg("Platform settings saved.");
    } catch (ex: any) {
      setErr(ex.message);
    }
  }

  function toggleLang(lang: string) {
    const cur: string[] = settings.enabled_languages || [];
    const next = cur.includes(lang) ? cur.filter((x) => x !== lang) : [...cur, lang];
    setSettings({ ...settings, enabled_languages: next });
  }

  if (!me) return <div className="p-8 text-slate-400">Loading Admin Console...</div>;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900 px-6 py-4 flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-amber-400">OCJ Admin Console</h1>
          <p className="text-xs text-slate-400">{me.email}</p>
        </div>
        <div className="flex items-center gap-3">
          {(["users", "settings", "monitor", "audit"] as const).map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`px-3 py-1.5 rounded-lg text-sm font-medium capitalize ${
                tab === t ? "bg-amber-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
              }`}
            >
              {t === "audit" ? "Audit Logs" : t}
            </button>
          ))}
          <button
            onClick={async () => {
              await logoutUser();
              router.push("/admin-login");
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

        {tab === "users" && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 space-y-4">
              <h2 className="font-semibold text-lg">Create Teacher / Student</h2>
              <form onSubmit={handleCreateUser} className="space-y-3">
                <input
                  required
                  placeholder="Full Name"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                />
                <input
                  required
                  type="email"
                  placeholder="Email"
                  value={newEmail}
                  onChange={(e) => setNewEmail(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                />
                <select
                  value={newRole}
                  onChange={(e) => setNewRole(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                >
                  <option value="student">Student</option>
                  <option value="teacher">Teacher / Judge</option>
                  <option value="admin">Admin</option>
                </select>
                <input
                  type="password"
                  placeholder="Password (optional, auto-generated if empty)"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                />
                <button type="submit" className="w-full py-2 rounded-lg bg-amber-600 hover:bg-amber-500 text-sm font-semibold">
                  Create User
                </button>
              </form>

              <div className="pt-4 border-t border-slate-800 space-y-2">
                <h3 className="font-semibold text-sm">Bulk CSV Import Students</h3>
                <p className="text-xs text-slate-400">CSV columns: <code>name,email,password</code></p>
                <input type="file" accept=".csv" onChange={handleCsvUpload} className="text-xs text-slate-300" />
              </div>
            </div>

            <div className="lg:col-span-2 bg-slate-900 border border-slate-800 rounded-xl p-5 overflow-x-auto">
              <h2 className="font-semibold text-lg mb-4">Users ({users.length})</h2>
              <table className="w-full text-sm text-left">
                <thead className="text-xs uppercase text-slate-400 border-b border-slate-800">
                  <tr>
                    <th className="py-2">Name</th>
                    <th>Email</th>
                    <th>Role</th>
                    <th>Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800">
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td className="py-2.5">{u.name}</td>
                      <td className="text-slate-300">{u.email}</td>
                      <td>
                        <span className="px-2 py-0.5 rounded bg-slate-800 text-xs uppercase">{u.role}</span>
                      </td>
                      <td>{u.is_active ? "Active" : "Disabled"}</td>
                      <td className="space-x-2">
                        <button onClick={() => handleToggleActive(u)} className="text-xs text-indigo-400 hover:underline">
                          {u.is_active ? "Disable" : "Enable"}
                        </button>
                        {u.id !== me.id && (
                          <button onClick={() => handleDeleteUser(u.id)} className="text-xs text-red-400 hover:underline">
                            Delete
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {tab === "settings" && settings && (
          <form onSubmit={handleSaveSettings} className="bg-slate-900 border border-slate-800 rounded-xl p-6 max-w-2xl space-y-5">
            <h2 className="font-semibold text-lg">Languages, Execution Limits &amp; AI Judge</h2>
            <div>
              <label className="block text-sm text-slate-300 mb-2">Enabled Languages</label>
              <div className="flex flex-wrap gap-3">
                {ALL_LANGS.map((lang) => (
                  <label key={lang} className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-950 border border-slate-800 text-sm">
                    <input
                      type="checkbox"
                      checked={(settings.enabled_languages || []).includes(lang)}
                      onChange={() => toggleLang(lang)}
                    />
                    {lang}
                  </label>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-4">
              <div>
                <label className="block text-xs text-slate-400 mb-1">Default Time Limit (ms)</label>
                <input
                  type="number"
                  value={settings.default_time_limit_ms}
                  onChange={(e) => setSettings({ ...settings, default_time_limit_ms: Number(e.target.value) })}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Max Time Limit (ms)</label>
                <input
                  type="number"
                  value={settings.max_time_limit_ms}
                  onChange={(e) => setSettings({ ...settings, max_time_limit_ms: Number(e.target.value) })}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Default Memory Limit (MB)</label>
                <input
                  type="number"
                  value={settings.default_memory_limit_mb}
                  onChange={(e) => setSettings({ ...settings, default_memory_limit_mb: Number(e.target.value) })}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Max Memory Limit (MB)</label>
                <input
                  type="number"
                  value={settings.max_memory_limit_mb}
                  onChange={(e) => setSettings({ ...settings, max_memory_limit_mb: Number(e.target.value) })}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm"
                />
              </div>
            </div>

            <label className="flex items-center gap-3 text-sm">
              <input
                type="checkbox"
                checked={!!settings.ai_judge_enabled}
                onChange={(e) => setSettings({ ...settings, ai_judge_enabled: e.target.checked })}
              />
              Enable Groq AI Judge globally
            </label>

            <button type="submit" className="px-5 py-2 rounded-lg bg-amber-600 hover:bg-amber-500 text-sm font-semibold">
              Save Platform Controls
            </button>
          </form>
        )}

        {tab === "monitor" && monitor && (
          <div className="space-y-6">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
              <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
                <div className="text-xs text-slate-400">Redis Queue Depth</div>
                <div className="text-2xl font-bold mt-1">{monitor.queue_depth}</div>
              </div>
              <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
                <div className="text-xs text-slate-400">Celery Workers Online</div>
                <div className="text-2xl font-bold mt-1">{monitor.workers?.length || 0}</div>
              </div>
              <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
                <div className="text-xs text-slate-400">Runner Status</div>
                <div className="text-lg font-bold mt-1 text-emerald-400">{monitor.runner?.ok ? "Healthy" : "Degraded"}</div>
              </div>
              <div className="bg-slate-900 border border-slate-800 rounded-xl p-4">
                <div className="text-xs text-slate-400">Total Submissions</div>
                <div className="text-2xl font-bold mt-1">{monitor.counts?.submissions || 0}</div>
              </div>
            </div>

            <div className="bg-slate-900 border border-slate-800 rounded-xl p-5">
              <div className="flex items-center justify-between mb-3">
                <h2 className="font-semibold">Recent Email Logs</h2>
                <button onClick={loadAll} className="text-xs text-indigo-400 hover:underline">Refresh</button>
              </div>
              <table className="w-full text-xs text-left">
                <thead className="text-slate-400 border-b border-slate-800">
                  <tr>
                    <th className="py-2">Recipient</th>
                    <th>Type</th>
                    <th>Status</th>
                    <th>Attempts</th>
                    <th>Time</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800">
                  {(monitor.recent_emails || []).map((e: any) => (
                    <tr key={e.id}>
                      <td className="py-2">{e.recipient}</td>
                      <td>{e.email_type}</td>
                      <td>{e.status}</td>
                      <td>{e.attempts}</td>
                      <td>{new Date(e.created_at).toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {tab === "audit" && (
          <div className="bg-slate-900 border border-slate-800 rounded-xl p-5 overflow-x-auto">
            <h2 className="font-semibold text-lg mb-3">Audit Logs</h2>
            <table className="w-full text-xs text-left">
              <thead className="text-slate-400 border-b border-slate-800">
                <tr>
                  <th className="py-2">Time</th>
                  <th>Actor</th>
                  <th>Role</th>
                  <th>Action</th>
                  <th>Target</th>
                  <th>IP</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800">
                {auditLogs.map((a) => (
                  <tr key={a.id}>
                    <td className="py-2">{new Date(a.created_at).toLocaleString()}</td>
                    <td>{a.actor_email}</td>
                    <td>{a.actor_role}</td>
                    <td className="font-mono text-indigo-300">{a.action}</td>
                    <td>{a.target_type}:{a.target_id}</td>
                    <td>{a.ip_address}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </main>
    </div>
  );
}
