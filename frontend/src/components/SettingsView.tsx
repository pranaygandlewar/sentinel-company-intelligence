import { CheckCircle2, Cpu, RefreshCw, Server, Shield, XCircle } from "lucide-react";
import { API_BASE_URL } from "../api/client";
import { AIHealthResponse, HealthResponse } from "../types/investigation";
import { formatTimestamp } from "../utils/format";

interface SettingsViewProps {
  health: HealthResponse | null;
  checking: boolean;
  onRefreshHealth: () => void;
  aiHealth: AIHealthResponse | null;
  checkingAi: boolean;
  onRefreshAiHealth: () => void;
}

export function SettingsView({
  health,
  checking,
  onRefreshHealth,
  aiHealth,
  checkingAi,
  onRefreshAiHealth,
}: SettingsViewProps) {
  return (
    <div className="space-y-6">
      <div className="border-b border-slate-800/80 pb-5">
        <h1 className="text-xl font-semibold text-slate-100">Platform Settings</h1>
        <p className="mt-1 text-sm text-slate-400">
          Environment configuration, backend telemetry, Gemini provider health, and Evidence
          Integrity controls.
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="panel-surface rounded-xl p-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Server className="h-4 w-4 text-cyan-400" />
              <h2 className="text-sm font-semibold text-slate-100">Backend Connectivity</h2>
            </div>
            <button
              type="button"
              onClick={onRefreshHealth}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-800 bg-obsidian-950 px-2.5 py-1 text-xs text-slate-300 hover:border-slate-700"
            >
              <RefreshCw className={`h-3 w-3 ${checking ? "animate-spin" : ""}`} />
              Check Health
            </button>
          </div>

          <dl className="mt-4 space-y-3 text-xs">
            <div className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-obsidian-950 px-3.5 py-2.5">
              <dt className="text-slate-400">Configured API URL</dt>
              <dd className="font-mono text-slate-200">{API_BASE_URL}</dd>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-obsidian-950 px-3.5 py-2.5">
              <dt className="text-slate-400">Health Status</dt>
              <dd className="inline-flex items-center gap-1.5 font-mono">
                {health?.status === "ok" ? (
                  <>
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                    <span className="text-emerald-300">ok</span>
                  </>
                ) : (
                  <>
                    <XCircle className="h-3.5 w-3.5 text-rose-400" />
                    <span className="text-rose-300">unavailable</span>
                  </>
                )}
              </dd>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-obsidian-950 px-3.5 py-2.5">
              <dt className="text-slate-400">SQLite Database</dt>
              <dd className="font-mono text-slate-200">{health?.database ?? "unknown"}</dd>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-obsidian-950 px-3.5 py-2.5">
              <dt className="text-slate-400">API Version</dt>
              <dd className="font-mono text-slate-200">{health?.version ?? "—"}</dd>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-obsidian-950 px-3.5 py-2.5">
              <dt className="text-slate-400">Last Checked</dt>
              <dd className="font-mono text-slate-400">
                {health?.timestamp ? formatTimestamp(health.timestamp) : "—"}
              </dd>
            </div>
          </dl>
        </section>

        <section className="panel-surface rounded-xl p-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Cpu className="h-4 w-4 text-cyan-400" />
              <h2 className="text-sm font-semibold text-slate-100">AI Provider Health</h2>
            </div>
            <button
              type="button"
              onClick={onRefreshAiHealth}
              disabled={checkingAi}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-800 bg-obsidian-950 px-2.5 py-1 text-xs text-slate-300 hover:border-slate-700 disabled:opacity-60"
            >
              <RefreshCw className={`h-3 w-3 ${checkingAi ? "animate-spin" : ""}`} />
              Test Gemini
            </button>
          </div>

          <dl className="mt-4 space-y-3 text-xs">
            <div className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-obsidian-950 px-3.5 py-2.5">
              <dt className="text-slate-400">Provider / Model</dt>
              <dd className="font-mono text-slate-200">
                {aiHealth ? `${aiHealth.provider} · ${aiHealth.model}` : "Not tested yet"}
              </dd>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-obsidian-950 px-3.5 py-2.5">
              <dt className="text-slate-400">Connectivity Status</dt>
              <dd className="inline-flex items-center gap-1.5 font-mono">
                {aiHealth ? (
                  aiHealth.status === "connected" ? (
                    <>
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                      <span className="text-emerald-300">{aiHealth.status}</span>
                    </>
                  ) : (
                    <>
                      <XCircle className="h-3.5 w-3.5 text-rose-400" />
                      <span className="text-rose-300">{aiHealth.status}</span>
                    </>
                  )
                ) : (
                  <span className="text-slate-500">Click Test Gemini</span>
                )}
              </dd>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-slate-800/80 bg-obsidian-950 px-3.5 py-2.5">
              <dt className="text-slate-400">Latency</dt>
              <dd className="font-mono text-slate-200">
                {aiHealth?.latency_ms != null ? `${aiHealth.latency_ms} ms` : "—"}
              </dd>
            </div>
            <div className="rounded-lg border border-slate-800/80 bg-obsidian-950 px-3.5 py-2.5">
              <dt className="text-slate-400">Message</dt>
              <dd className="mt-1 text-slate-300">
                {aiHealth?.message ?? "Run a live check via GET /api/ai/health."}
              </dd>
            </div>
          </dl>
        </section>

        <section className="panel-surface rounded-xl p-5 lg:col-span-2">
          <div className="flex items-center gap-2">
            <Shield className="h-4 w-4 text-cyan-400" />
            <h2 className="text-sm font-semibold text-slate-100">
              Evidence Integrity Policy
            </h2>
          </div>

          <div className="mt-4 grid gap-3 text-xs leading-relaxed text-slate-400 md:grid-cols-2">
            <p className="rounded-lg border border-slate-800/80 bg-obsidian-950 p-3.5">
              <span className="font-semibold text-slate-200">Zero-Fabrication Rule:</span>{" "}
              SENTINEL never generates synthetic sources, placeholder excerpts, or ungrounded
              claims. All credentials stay strictly on the backend.
            </p>
            <p className="rounded-lg border border-slate-800/80 bg-obsidian-950 p-3.5">
              <span className="font-semibold text-slate-200">Deterministic Guardrails:</span>{" "}
              Every verified claim is matched against persisted{" "}
              <code className="font-mono text-cyan-300">ResearchSource</code> text, and every
              report statement cites verified claim IDs.
            </p>
          </div>
        </section>
      </div>
    </div>
  );
}
