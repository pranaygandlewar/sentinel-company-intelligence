import {
  Activity,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  Cpu,
  Database,
  FileSearch,
  Globe,
  Loader2,
  ShieldCheck,
} from "lucide-react";
import { HealthResponse, InvestigationSummary } from "../types/investigation";
import { formatTimestamp } from "../utils/format";
import { DeleteInvestigationButton } from "./DeleteInvestigationButton";
import { InvestigationLaunchForm } from "./InvestigationLaunchForm";
import { StatusBadge } from "./StatusBadge";

interface DashboardViewProps {
  investigations: InvestigationSummary[];
  loading: boolean;
  health: HealthResponse | null;
  executingIds: Set<string>;
  deletingIds: Set<string>;
  onCreateAndExecute: (
    companyName: string,
    websiteUrl: string,
    additionalUrls: string[]
  ) => Promise<void>;
  onSelectInvestigation: (id: string) => void;
  onDeleteInvestigation: (id: string) => void;
  onViewAllHistory: () => void;
}

const PIPELINE_STAGES = [
  {
    step: "01",
    name: "Research Agent",
    description: "Collects verifiable public company pages with SSRF and robots.txt guards.",
    icon: FileSearch,
  },
  {
    step: "02",
    name: "Verification Agent",
    description: "Extracts claims and validates every excerpt deterministically against sources.",
    icon: ShieldCheck,
  },
  {
    step: "03",
    name: "Analysis Agent",
    description: "Synthesizes verified facts, inferences, gaps, and exportable Markdown reports.",
    icon: Cpu,
  },
];

export function DashboardView({
  investigations,
  loading,
  health,
  executingIds,
  deletingIds,
  onCreateAndExecute,
  onSelectInvestigation,
  onDeleteInvestigation,
  onViewAllHistory,
}: DashboardViewProps) {
  const recentInvestigations = investigations.slice(0, 6);
  const completedCount = investigations.filter((item) => item.status === "completed").length;

  return (
    <div className="space-y-6">
      {/* Welcome Heading */}
      <div className="flex flex-col gap-3 border-b border-slate-800/80 pb-5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="inline-flex items-center gap-2 rounded-full border border-cyan-500/20 bg-cyan-500/10 px-2.5 py-0.5 text-[11px] font-medium text-cyan-300">
            <Activity className="h-3 w-3" />
            Intelligence Operations Console · Autonomous Pipeline Active
          </div>
          <h1 className="mt-2.5 text-2xl font-semibold tracking-tight text-slate-100">
            Welcome to SENTINEL
          </h1>
          <p className="mt-1 max-w-2xl text-sm text-slate-400">
            Autonomous company intelligence platform backed by the SENTINEL Evidence Ledger.
            Launch a target investigation below to collect sources, verify claims, and synthesize
            an auditable intelligence report.
          </p>
        </div>

        <div className="flex items-center gap-3 text-xs">
          <div className="panel-surface rounded-lg px-3 py-2">
            <span className="text-slate-500">Total Dossiers</span>
            <p className="mt-0.5 font-mono text-base font-semibold text-slate-100">
              {investigations.length}
            </p>
          </div>
          <div className="panel-surface rounded-lg px-3 py-2">
            <span className="text-slate-500">Completed</span>
            <p className="mt-0.5 font-mono text-base font-semibold text-emerald-300">
              {completedCount}
            </p>
          </div>
        </div>
      </div>

      {/* Investigation Creation & Launch Form */}
      <InvestigationLaunchForm onSubmit={onCreateAndExecute} />

      {/* Main Content Split: Recent Investigations + Platform Overview */}
      <div className="grid gap-6 xl:grid-cols-12">
        {/* Recent Investigation List */}
        <section className="panel-surface rounded-xl p-5 xl:col-span-7">
          <div className="mb-4 flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-slate-100">
                Recent Investigations
              </h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Select any dossier to inspect sources, evidence ledger, and intelligence report.
              </p>
            </div>
            {investigations.length > 0 && (
              <button
                type="button"
                onClick={onViewAllHistory}
                className="text-xs font-medium text-cyan-400 hover:text-cyan-300"
              >
                View all
              </button>
            )}
          </div>

          {loading ? (
            <div className="space-y-2.5">
              {[1, 2, 3].map((row) => (
                <div
                  key={row}
                  className="h-16 animate-pulse rounded-lg border border-slate-800/70 bg-obsidian-900"
                />
              ))}
            </div>
          ) : recentInvestigations.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-800 bg-obsidian-950/60 px-6 py-10 text-center">
              <Clock className="mx-auto h-7 w-7 text-slate-600" />
              <p className="mt-2.5 text-sm font-medium text-slate-300">
                No investigations recorded yet
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Enter a company name and website above to launch your first investigation.
              </p>
            </div>
          ) : (
            <div className="divide-y divide-slate-800/70 rounded-lg border border-slate-800/80 bg-obsidian-950/50">
              {recentInvestigations.map((inv) => {
                const isRunning = executingIds.has(inv.id);
                const isDeleting = deletingIds.has(inv.id);
                return (
                  <div
                    key={inv.id}
                    className="flex items-center justify-between gap-3 px-4 py-3.5 transition-colors hover:bg-slate-800/40"
                  >
                    <button
                      type="button"
                      onClick={() => onSelectInvestigation(inv.id)}
                      className="flex min-w-0 flex-1 items-center justify-between gap-3 text-left"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2.5">
                          <span className="truncate text-sm font-medium text-slate-100">
                            {inv.company_name}
                          </span>
                          <StatusBadge status={inv.status} />
                          {isRunning && (
                            <Loader2 className="h-3.5 w-3.5 animate-spin text-cyan-400" />
                          )}
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
                          <span className="inline-flex items-center gap-1 truncate">
                            <Globe className="h-3 w-3 shrink-0" />
                            {inv.website_url ?? "No website specified"}
                          </span>
                          <span>·</span>
                          <span className="font-mono text-[11px]">
                            {formatTimestamp(inv.created_at)}
                          </span>
                        </div>
                      </div>
                      <ArrowUpRight className="h-4 w-4 shrink-0 text-slate-500" />
                    </button>
                    <div className="shrink-0">
                      <DeleteInvestigationButton
                        companyName={inv.company_name}
                        isDeleting={isDeleting}
                        disabled={isRunning}
                        onConfirmDelete={() => onDeleteInvestigation(inv.id)}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {/* Platform Overview */}
        <section className="panel-surface rounded-xl p-5 xl:col-span-5">
          <div className="mb-4">
            <h2 className="text-sm font-semibold text-slate-100">Platform Overview</h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Three-agent intelligence architecture &amp; Evidence Ledger safeguards.
            </p>
          </div>

          <div className="space-y-3">
            {PIPELINE_STAGES.map((stage) => {
              const Icon = stage.icon;
              return (
                <div
                  key={stage.step}
                  className="rounded-lg border border-slate-800/80 bg-obsidian-950/70 p-3.5"
                >
                  <div className="flex items-start gap-3">
                    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-slate-700/80 bg-obsidian-850 text-cyan-400">
                      <Icon className="h-4 w-4" />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-slate-200">
                          <span className="mr-1.5 font-mono text-cyan-400">{stage.step}</span>
                          {stage.name}
                        </span>
                        <span className="rounded border border-emerald-500/25 bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
                          Active
                        </span>
                      </div>
                      <p className="mt-1 text-xs leading-relaxed text-slate-400">
                        {stage.description}
                      </p>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          <div className="mt-4 rounded-lg border border-slate-800/80 bg-obsidian-900 p-3.5 text-xs">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 font-medium text-slate-300">
                <Database className="h-3.5 w-3.5 text-cyan-400" />
                Backend Storage
              </span>
              <span className="inline-flex items-center gap-1 font-mono text-[11px] text-slate-300">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                {health ? `SQLite (${health.database})` : "Connecting..."}
              </span>
            </div>
            <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">
              Strict Evidence Integrity: SENTINEL verifies every excerpt against persisted
              sources and rejects unsupported statements or fabricated citations.
            </p>
          </div>
        </section>
      </div>
    </div>
  );
}
