import { useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Cpu,
  Download,
  ExternalLink,
  FileSearch,
  FileText,
  Globe,
  HelpCircle,
  Info,
  Loader2,
  Play,
  RefreshCw,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  GroundedReportStatement,
  InvestigationDetail,
  InvestigationEvent,
  InvestigationReportResponse,
  InvestigationStatus,
  ResearchSource,
} from "../types/investigation";
import { formatTimestamp } from "../utils/format";
import { EvidenceLedgerTable } from "./EvidenceLedgerTable";
import { StatusBadge } from "./StatusBadge";

interface InvestigationWorkspaceProps {
  investigation: InvestigationDetail | null;
  sources: ResearchSource[];
  events: InvestigationEvent[];
  reportDetail: InvestigationReportResponse | null;
  loading: boolean;
  isExecuting: boolean;
  error: string | null;
  executionError: string | null;
  onBack: () => void;
  onRefresh: (id: string) => void;
  onExecute: (id: string) => void;
  onDownloadReport: (id: string, companyName: string) => Promise<void>;
}

const STAGE_ORDER: Record<InvestigationStatus, number> = {
  pending: 0,
  researching: 1,
  research_completed: 2,
  verifying: 3,
  verified: 4,
  analyzing: 5,
  completed: 6,
  failed: -1,
};

function getStageState(
  stage: "research" | "verification" | "analysis",
  status: InvestigationStatus,
  events: InvestigationEvent[]
): "completed" | "running" | "failed" | "awaiting" {
  const hasFailedInStage = events.some((e) => {
    if (stage === "research") return e.event_type === "research_failed";
    if (stage === "verification") return e.event_type === "verification_failed";
    return e.event_type === "analysis_failed";
  });
  const hasCompletedInStage = events.some((e) => {
    if (stage === "research") return e.event_type === "research_completed";
    if (stage === "verification") return e.event_type === "verification_completed";
    return e.event_type === "analysis_completed";
  });

  if (stage === "research") {
    if (status === "researching") return "running";
    if (hasCompletedInStage || STAGE_ORDER[status] >= 2) return "completed";
    if (status === "failed" && hasFailedInStage) return "failed";
    return "awaiting";
  }

  if (stage === "verification") {
    if (status === "verifying") return "running";
    if (hasCompletedInStage || STAGE_ORDER[status] >= 4) return "completed";
    if (status === "failed" && hasFailedInStage) return "failed";
    return "awaiting";
  }

  if (status === "analyzing") return "running";
  if (hasCompletedInStage || status === "completed") return "completed";
  if (status === "failed" && hasFailedInStage) return "failed";
  return "awaiting";
}

function getReadableFailureExplanation(
  errorCode: string | null | undefined,
  errorMessage: string | null | undefined
): { title: string; detail: string } {
  const code = (errorCode || "").toLowerCase();
  const msg = errorMessage || "";

  if (code === "http_403_forbidden" || msg.includes("403")) {
    return {
      title: "Target Website Denied Automated Access (HTTP 403 Forbidden)",
      detail:
        "The target website blocked automated retrieval (for example, via a web application firewall or bot-protection policy). SENTINEL strictly respects website access controls and does not bypass restrictions. Try supplying additional publicly accessible company URLs (such as an About, Newsroom, or Investor Relations page) when creating a new investigation.",
    };
  }
  if (code === "http_401_unauthorized" || msg.includes("401")) {
    return {
      title: "Authentication Required (HTTP 401 Unauthorized)",
      detail:
        "The target resource requires authentication. SENTINEL only investigates publicly accessible pages and does not bypass login gates.",
    };
  }
  if (code === "http_429_rate_limited" || msg.includes("429")) {
    return {
      title: "Rate Limited by Target Website (HTTP 429)",
      detail:
        "The target server throttled incoming requests. Wait briefly before retrying or supply specific public subpage URLs.",
    };
  }
  if (code === "http_404_not_found" || msg.includes("404")) {
    return {
      title: "Target Page Not Found (HTTP 404)",
      detail:
        "The supplied URL returned HTTP 404 Not Found. Verify the domain and path or provide valid public company URLs.",
    };
  }
  if (code === "connection_timeout") {
    return {
      title: "Connection Timed Out",
      detail:
        "The target website did not respond within the configured timeout window.",
    };
  }
  if (code === "dns_failure") {
    return {
      title: "Domain Resolution Failed",
      detail:
        "Could not resolve the target domain name via DNS. Check the website URL for typos.",
    };
  }
  if (code === "robots_disallowed") {
    return {
      title: "Disallowed by Target robots.txt",
      detail:
        "The target website's robots.txt policy disallows automated crawling for the requested path. SENTINEL strictly honors robots.txt directives.",
    };
  }
  if (code === "response_too_large") {
    return {
      title: "Response Exceeded Maximum Size Limit",
      detail:
        "The target document exceeded SENTINEL's bounded response-size limit without truncation enabled.",
    };
  }
  if (code === "ssrf_blocked") {
    return {
      title: "Blocked by URL Security Policy",
      detail:
        "The target URL or resolved IP address points to a restricted, private, or internal network range.",
    };
  }
  return {
    title: "Investigation Execution Failed",
    detail: msg || "An error occurred during pipeline execution.",
  };
}

export function InvestigationWorkspace({
  investigation,
  sources,
  events,
  reportDetail,
  loading,
  isExecuting,
  error,
  executionError,
  onBack,
  onRefresh,
  onExecute,
  onDownloadReport,
}: InvestigationWorkspaceProps) {
  const [expandedSourceIds, setExpandedSourceIds] = useState<Record<string, boolean>>({});
  const [downloadingReport, setDownloadingReport] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  if (loading && !investigation) {
    return (
      <div className="space-y-4">
        <div className="h-28 animate-pulse rounded-xl border border-slate-800 bg-obsidian-900" />
        <div className="h-64 animate-pulse rounded-xl border border-slate-800 bg-obsidian-900" />
      </div>
    );
  }

  if (error || !investigation) {
    return (
      <div className="panel-surface rounded-xl p-6">
        <button
          type="button"
          onClick={onBack}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400 hover:text-slate-200"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Dashboard
        </button>
        <div className="mt-4 rounded-lg border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-200">
          {error || "Investigation record could not be loaded."}
        </div>
      </div>
    );
  }

  const isRunningStatus =
    isExecuting ||
    investigation.status === "researching" ||
    investigation.status === "verifying" ||
    investigation.status === "analyzing";

  const researchState = getStageState("research", investigation.status, events);
  const verificationState = getStageState("verification", investigation.status, events);
  const analysisState = getStageState("analysis", investigation.status, events);

  const pipelineCards = [
    {
      name: "Research Agent",
      description: "Retrieves homepage and prioritized public company pages safely.",
      state: researchState,
      icon: FileSearch,
    },
    {
      name: "Verification Agent",
      description: "Extracts claims and grounds excerpts deterministically against sources.",
      state: verificationState,
      icon: ShieldCheck,
    },
    {
      name: "Analysis Agent",
      description: "Synthesizes verified facts, inferences, gaps, and exportable report.",
      state: analysisState,
      icon: Cpu,
    },
  ];

  const evidenceRecords = investigation.evidence_records ?? [];
  const supportedCount = evidenceRecords.filter((r) => r.verdict === "Supported").length;
  const contradictedCount = evidenceRecords.filter((r) => r.verdict === "Contradicted").length;
  const unverifiedCount = evidenceRecords.filter((r) => r.verdict === "Unverified").length;

  async function handleDownloadClick() {
    if (!investigation || downloadingReport) return;
    setDownloadError(null);
    setDownloadingReport(true);
    try {
      await onDownloadReport(investigation.id, investigation.company_name);
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : "Failed to download report.");
    } finally {
      setDownloadingReport(false);
    }
  }

  const canRun =
    (Boolean(investigation.website_url) ||
      (investigation.additional_urls?.length ?? 0) > 0) &&
    !isRunningStatus;
  const failureExplanation = getReadableFailureExplanation(
    investigation.error_code,
    executionError || investigation.error_message
  );
  const runLabel =
    investigation.status === "completed"
      ? "Re-run Full Pipeline"
      : investigation.status === "failed"
        ? "Retry Investigation"
        : "Execute Pipeline";

  return (
    <div className="space-y-6">
      {/* Top Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={onBack}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-obsidian-900 px-3 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:border-slate-700 hover:text-slate-100"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back
        </button>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => onRefresh(investigation.id)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-obsidian-900 px-3 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:border-slate-700 hover:text-slate-100"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>

          <button
            type="button"
            disabled={!canRun}
            onClick={() => onExecute(investigation.id)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-400/30 bg-cyan-500/15 px-3.5 py-1.5 text-xs font-medium text-cyan-200 transition-colors hover:bg-cyan-500/25 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isRunningStatus ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Executing Pipeline...
              </>
            ) : (
              <>
                <Play className="h-3.5 w-3.5" />
                {runLabel}
              </>
            )}
          </button>
        </div>
      </div>

      {/* Company Overview & Investigation Status */}
      <section className="panel-surface rounded-xl p-6">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="text-xl font-semibold text-slate-100">
                {investigation.company_name}
              </h1>
              <StatusBadge status={investigation.status} />
            </div>

            <div className="mt-2.5 flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-slate-400">
              <span className="inline-flex items-center gap-1.5">
                <Globe className="h-3.5 w-3.5 text-slate-500" />
                {investigation.website_url ? (
                  <a
                    href={investigation.website_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-cyan-400 hover:text-cyan-300"
                  >
                    {investigation.website_url}
                    <ExternalLink className="h-3 w-3" />
                  </a>
                ) : (
                  <span className="text-slate-500">No official website provided</span>
                )}
              </span>

              <span className="font-mono text-[11px] text-slate-500">
                ID: {investigation.id}
              </span>
            </div>

            {investigation.additional_urls && investigation.additional_urls.length > 0 && (
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                <span className="text-slate-500">Additional URLs:</span>
                {investigation.additional_urls.map((extraUrl) => (
                  <a
                    key={extraUrl}
                    href={extraUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 rounded border border-slate-800 bg-obsidian-950 px-2 py-0.5 text-cyan-400 hover:text-cyan-300"
                  >
                    {extraUrl}
                    <ExternalLink className="h-2.5 w-2.5" />
                  </a>
                ))}
              </div>
            )}
          </div>

          <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-3">
            <div className="rounded-lg border border-slate-800/80 bg-obsidian-950 px-3.5 py-2.5">
              <span className="text-[11px] text-slate-500">Created</span>
              <p className="mt-0.5 font-mono text-slate-200">
                {formatTimestamp(investigation.created_at)}
              </p>
            </div>
            <div className="rounded-lg border border-slate-800/80 bg-obsidian-950 px-3.5 py-2.5">
              <span className="text-[11px] text-slate-500">Updated</span>
              <p className="mt-0.5 font-mono text-slate-200">
                {formatTimestamp(investigation.updated_at)}
              </p>
            </div>
            <div className="col-span-2 rounded-lg border border-slate-800/80 bg-obsidian-950 px-3.5 py-2.5 sm:col-span-1">
              <span className="text-[11px] text-slate-500">Completed</span>
              <p className="mt-0.5 font-mono text-slate-200">
                {investigation.status === "completed"
                  ? formatTimestamp(reportDetail?.generated_at || investigation.updated_at)
                  : "—"}
              </p>
            </div>
          </div>
        </div>

        {isRunningStatus && (
          <div className="mt-4 flex items-start gap-2.5 rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-3.5 py-3 text-xs text-cyan-200">
            <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-cyan-400" />
            <div>
              <span className="font-medium">Autonomous pipeline running:</span>{" "}
              <span className="font-mono">{investigation.status}</span>. Live progress events
              below update automatically from <code className="font-mono">/events</code> while
              Research, Verification, and Analysis complete. You can safely browse other views
              without interrupting execution.
            </div>
          </div>
        )}

        {(investigation.status === "failed" || executionError) && (
          <div
            role="alert"
            className="mt-4 flex flex-wrap items-start justify-between gap-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-3 text-xs text-rose-200"
          >
            <div className="flex items-start gap-2.5">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
              <div>
                <div className="font-semibold text-rose-100">
                  {failureExplanation.title}
                </div>
                <div className="mt-1 leading-relaxed text-rose-200/90">
                  {failureExplanation.detail}
                </div>
                {(executionError || investigation.error_message) && (
                  <div className="mt-1.5 font-mono text-[11px] text-rose-300/80">
                    Detail: {executionError || investigation.error_message}
                  </div>
                )}
              </div>
            </div>
            {canRun && (
              <button
                type="button"
                onClick={() => onExecute(investigation.id)}
                className="rounded border border-rose-400/40 px-2.5 py-1 text-xs font-medium hover:bg-rose-500/20"
              >
                Retry Pipeline
              </button>
            )}
          </div>
        )}

        {investigation.status !== "failed" &&
          !executionError &&
          investigation.error_message && (
            <div className="mt-4 flex items-start gap-2.5 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3.5 py-3 text-xs text-amber-200">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
              <div>
                <div className="font-semibold text-amber-100">
                  {failureExplanation.title}
                </div>
                <div className="mt-0.5 text-amber-200/90">
                  {failureExplanation.detail} Retained {sources.length} valid source(s) from
                  additional accessible URLs.
                </div>
              </div>
            </div>
          )}

        {!investigation.website_url &&
          (!investigation.additional_urls || investigation.additional_urls.length === 0) && (
          <div className="mt-4 flex items-start gap-2.5 rounded-lg border border-amber-500/25 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <span>
              This dossier was created without a website URL. A valid HTTP/HTTPS website URL is
              required to run the Research Agent.
            </span>
          </div>
        )}
      </section>

      {/* Pipeline Stages + Live Events Timeline */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* 3-Stage Status + Live Events */}
        <section className="panel-surface rounded-xl p-5 lg:col-span-6">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-100">
              Agent Pipeline &amp; Live Events
            </h2>
            <span className="font-mono text-[11px] text-slate-500">
              {events.length} event(s)
            </span>
          </div>

          {/* 3-Stage Cards */}
          <div className="mb-5 grid gap-2.5 sm:grid-cols-3">
            {pipelineCards.map((stage) => {
              const Icon = stage.icon;
              return (
                <div
                  key={stage.name}
                  className={`rounded-lg border p-3 ${
                    stage.state === "running"
                      ? "border-cyan-500/40 bg-cyan-500/10"
                      : stage.state === "completed"
                        ? "border-emerald-500/30 bg-emerald-500/5"
                        : stage.state === "failed"
                          ? "border-rose-500/30 bg-rose-500/5"
                          : "border-slate-800/80 bg-obsidian-950/70"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <Icon className="h-4 w-4 text-cyan-400" />
                    {stage.state === "running" ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin text-cyan-400" />
                    ) : stage.state === "completed" ? (
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                    ) : stage.state === "failed" ? (
                      <AlertCircle className="h-3.5 w-3.5 text-rose-400" />
                    ) : (
                      <Clock className="h-3.5 w-3.5 text-slate-600" />
                    )}
                  </div>
                  <div className="mt-2 text-xs font-semibold text-slate-200">{stage.name}</div>
                  <div className="mt-0.5 text-[11px] capitalize text-slate-400">
                    {stage.state}
                  </div>
                </div>
              );
            })}
          </div>

          {/* Real Events Log */}
          {events.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-800 bg-obsidian-950/60 p-5 text-center text-xs text-slate-500">
              No execution events recorded yet.
            </div>
          ) : (
            <ol className="max-h-80 space-y-3 overflow-y-auto pr-1">
              {events.map((ev) => (
                <li
                  key={ev.id}
                  className="rounded-lg border border-slate-800/70 bg-obsidian-950/70 px-3.5 py-2.5 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="rounded border border-slate-700/80 bg-slate-800/70 px-1.5 py-0.5 font-mono text-[10px] uppercase text-cyan-300">
                        {ev.stage}
                      </span>
                      <span className="font-mono text-[11px] font-medium text-slate-300">
                        {ev.event_type}
                      </span>
                    </div>
                    <span className="font-mono text-[10px] text-slate-500">
                      {formatTimestamp(ev.created_at)}
                    </span>
                  </div>
                  <p className="mt-1.5 leading-relaxed text-slate-300">{ev.message}</p>
                  {ev.details && Object.keys(ev.details).length > 0 && (
                    <div className="mt-1.5 flex flex-wrap gap-1.5 font-mono text-[10px]">
                      {typeof ev.details.validation === "string" && (
                        <span className="rounded border border-slate-800 bg-obsidian-900 px-1.5 py-0.5 text-slate-400">
                          validation: {ev.details.validation}
                        </span>
                      )}
                      {typeof ev.details.robots_txt === "string" && (
                        <span className="rounded border border-slate-800 bg-obsidian-900 px-1.5 py-0.5 text-slate-400">
                          robots: {ev.details.robots_txt}
                        </span>
                      )}
                      {typeof ev.details.http_status === "number" && (
                        <span className="rounded border border-slate-800 bg-obsidian-900 px-1.5 py-0.5 text-slate-300">
                          HTTP {ev.details.http_status}
                        </span>
                      )}
                      {typeof ev.details.error_code === "string" && (
                        <span className="rounded border border-rose-500/30 bg-rose-500/10 px-1.5 py-0.5 text-rose-300">
                          {ev.details.error_code}
                        </span>
                      )}
                    </div>
                  )}
                  {ev.source_url && (
                    <a
                      href={ev.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="mt-1 inline-flex items-center gap-1 truncate text-[11px] text-cyan-400/90 hover:text-cyan-300"
                    >
                      {ev.source_url}
                      <ExternalLink className="h-2.5 w-2.5 shrink-0" />
                    </a>
                  )}
                </li>
              ))}
            </ol>
          )}
        </section>

        {/* Research Sources & Verification Summary */}
        <div className="space-y-6 lg:col-span-6">
          {/* Verification Summary */}
          <section className="panel-surface rounded-xl p-5">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-cyan-400" />
                <h2 className="text-sm font-semibold text-slate-100">Verification Summary</h2>
              </div>
              <span className="rounded border border-slate-800 bg-obsidian-950 px-2 py-0.5 font-mono text-[10px] text-slate-400">
                {evidenceRecords.length} claim(s)
              </span>
            </div>
            <div className="grid grid-cols-3 gap-3 text-center">
              <div className="rounded-lg border border-emerald-500/20 bg-obsidian-950 p-3">
                <div className="text-[11px] text-emerald-400">Supported</div>
                <div className="mt-1 font-mono text-lg font-semibold text-slate-100">
                  {supportedCount}
                </div>
              </div>
              <div className="rounded-lg border border-rose-500/20 bg-obsidian-950 p-3">
                <div className="text-[11px] text-rose-400">Contradicted</div>
                <div className="mt-1 font-mono text-lg font-semibold text-slate-100">
                  {contradictedCount}
                </div>
              </div>
              <div className="rounded-lg border border-amber-500/20 bg-obsidian-950 p-3">
                <div className="text-[11px] text-amber-400">Unverified</div>
                <div className="mt-1 font-mono text-lg font-semibold text-slate-100">
                  {unverifiedCount}
                </div>
              </div>
            </div>
          </section>

          {/* Persisted Research Sources */}
          <section className="panel-surface rounded-xl p-5">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <FileSearch className="h-4 w-4 text-cyan-400" />
                <h2 className="text-sm font-semibold text-slate-100">
                  Retrieved Research Sources
                </h2>
              </div>
              <span className="rounded border border-slate-800 bg-obsidian-950 px-2 py-0.5 font-mono text-[10px] text-slate-400">
                {sources.length} source(s)
              </span>
            </div>

            {sources.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-800 bg-obsidian-950/60 p-5 text-xs text-slate-400">
                No public web sources retrieved yet. Execute the pipeline to fetch and extract
                verifiable company pages.
              </div>
            ) : (
              <div className="max-h-72 space-y-2.5 overflow-y-auto pr-1">
                {sources.map((src) => {
                  const isOpen = Boolean(expandedSourceIds[src.id]);
                  const preview =
                    src.extracted_text.length > 260 && !isOpen
                      ? `${src.extracted_text.slice(0, 260)}...`
                      : src.extracted_text;
                  return (
                    <div
                      key={src.id}
                      className="rounded-lg border border-slate-800/80 bg-obsidian-950/70 p-3.5 text-xs"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="truncate font-semibold text-slate-100">
                            {src.page_title || src.source_url}
                          </div>
                          <a
                            href={src.source_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="mt-0.5 inline-flex max-w-full items-center gap-1 truncate text-[11px] text-cyan-400 hover:text-cyan-300"
                          >
                            <span className="truncate">{src.source_url}</span>
                            <ExternalLink className="h-3 w-3 shrink-0" />
                          </a>
                        </div>
                        <span
                          className={`shrink-0 rounded border px-1.5 py-0.5 font-mono text-[10px] ${
                            src.is_truncated || src.retrieval_status === "truncated"
                              ? "border-amber-500/30 bg-amber-500/10 text-amber-300"
                              : "border-emerald-500/25 bg-emerald-500/10 text-emerald-300"
                          }`}
                        >
                          {src.is_truncated || src.retrieval_status === "truncated"
                            ? "truncated (partial)"
                            : src.retrieval_status}
                          {src.http_status ? ` · ${src.http_status}` : ""}
                        </span>
                      </div>

                      <div className="mt-1.5 font-mono text-[10px] text-slate-500">
                        Retrieved: {formatTimestamp(src.retrieved_at)}
                      </div>

                      {src.extracted_text && (
                        <div className="mt-2">
                          <p className="whitespace-pre-line text-[11px] leading-relaxed text-slate-400">
                            {preview}
                          </p>
                          {src.extracted_text.length > 260 && (
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedSourceIds((prev) => ({
                                  ...prev,
                                  [src.id]: !prev[src.id],
                                }))
                              }
                              className="mt-1.5 inline-flex items-center gap-1 text-[11px] font-medium text-cyan-400 hover:text-cyan-300"
                            >
                              {isOpen ? (
                                <>
                                  <ChevronDown className="h-3 w-3" />
                                  Show less
                                </>
                              ) : (
                                <>
                                  <ChevronRight className="h-3 w-3" />
                                  Show full extracted text
                                </>
                              )}
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      </div>

      {/* Evidence Ledger Section */}
      <section className="panel-surface rounded-xl p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">
              SENTINEL Evidence Ledger
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Click any claim to inspect its original supporting and contradicting source
              excerpts.
            </p>
          </div>
          <span className="font-mono text-xs text-slate-400">
            {evidenceRecords.length} record(s)
          </span>
        </div>

        <EvidenceLedgerTable records={evidenceRecords} />
      </section>

      {/* Structured 12-Section Intelligence Report */}
      <section className="panel-surface rounded-xl p-6">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 pb-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-cyan-500/25 bg-cyan-500/10 text-cyan-400">
              <FileText className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-slate-100">
                Intelligence Assessment Report
              </h2>
              <p className="text-xs text-slate-400">
                {reportDetail
                  ? `Generated ${formatTimestamp(reportDetail.generated_at)} · Grounded in ${reportDetail.verified_claim_ids.length} claim(s)`
                  : "Report synthesis will populate automatically after Analysis completes."}
              </p>
            </div>
          </div>

          <button
            type="button"
            disabled={!reportDetail || downloadingReport}
            onClick={() => void handleDownloadClick()}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3.5 py-1.5 text-xs font-medium transition-colors ${
              reportDetail
                ? "border-cyan-400/30 bg-cyan-500/15 text-cyan-200 hover:bg-cyan-500/25"
                : "cursor-not-allowed border-slate-800 bg-obsidian-950 text-slate-500"
            }`}
          >
            {downloadingReport ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Downloading...
              </>
            ) : (
              <>
                <Download className="h-3.5 w-3.5" />
                Download Report (.md)
              </>
            )}
          </button>
        </div>

        {downloadError && (
          <div className="mb-4 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
            {downloadError}
          </div>
        )}

        {!reportDetail ? (
          <div className="rounded-lg border border-dashed border-slate-800 bg-obsidian-950/60 p-8 text-center text-xs text-slate-400">
            No intelligence report generated yet. Run the pipeline to generate a source-grounded
            report.
          </div>
        ) : (
          <div className="space-y-4">
            {/* 12. Overall Confidence Assessment Banner */}
            <div className="rounded-lg border border-slate-800 bg-obsidian-950 p-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Overall Confidence Assessment
                </div>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-sm font-semibold text-slate-100">
                    {Math.round(reportDetail.overall_confidence_assessment.overall_confidence * 100)}%
                  </span>
                  <span
                    className={`rounded border px-2 py-0.5 font-mono text-[11px] uppercase ${
                      reportDetail.overall_confidence_assessment.confidence_label === "high"
                        ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                        : reportDetail.overall_confidence_assessment.confidence_label === "moderate"
                          ? "border-amber-500/30 bg-amber-500/10 text-amber-300"
                          : "border-rose-500/30 bg-rose-500/10 text-rose-300"
                    }`}
                  >
                    {reportDetail.overall_confidence_assessment.confidence_label}
                  </span>
                </div>
              </div>
              <p className="mt-2 text-xs leading-relaxed text-slate-400">
                {reportDetail.overall_confidence_assessment.rationale}
              </p>
            </div>

            {/* 2. Executive Summary */}
            {reportDetail.executive_summary && (
              <div className="rounded-lg border border-slate-800/80 bg-obsidian-950/60 p-4">
                <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
                  <Cpu className="h-3.5 w-3.5 text-cyan-400" />
                  Executive Summary
                </div>
                <p className="mt-2 text-xs leading-relaxed text-slate-200">
                  {reportDetail.executive_summary}
                </p>
              </div>
            )}

            {/* Supported Factual Sections */}
            <div className="grid gap-4 md:grid-cols-2">
              {reportDetail.company_overview.length > 0 && (
                <GroundedSectionCard
                  title="Company Overview"
                  icon={<Globe className="h-3.5 w-3.5 text-cyan-400" />}
                  items={reportDetail.company_overview}
                />
              )}

              {reportDetail.company_identity_and_background.length > 0 && (
                <GroundedSectionCard
                  title="Company Identity & Background"
                  icon={<Info className="h-3.5 w-3.5 text-cyan-400" />}
                  items={reportDetail.company_identity_and_background}
                />
              )}

              {reportDetail.products_and_services.length > 0 && (
                <GroundedSectionCard
                  title="Products & Services"
                  icon={<FileSearch className="h-3.5 w-3.5 text-cyan-400" />}
                  items={reportDetail.products_and_services}
                />
              )}

              {reportDetail.business_activities.length > 0 && (
                <GroundedSectionCard
                  title="Business Activities"
                  icon={<Cpu className="h-3.5 w-3.5 text-cyan-400" />}
                  items={reportDetail.business_activities}
                />
              )}

              {(reportDetail.corporate_governance_and_audit?.length ?? 0) > 0 && (
                <GroundedSectionCard
                  title="Corporate Governance, Audit & Compliance"
                  icon={<ShieldCheck className="h-3.5 w-3.5 text-cyan-400" />}
                  items={reportDetail.corporate_governance_and_audit ?? []}
                />
              )}

              <GroundedSectionCard
                title="Verified Findings"
                icon={<CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />}
                items={reportDetail.verified_findings}
                emptyText="No verified findings established."
              />

              <GroundedSectionCard
                title="Contradictions & Conflicting Information"
                icon={<AlertTriangle className="h-3.5 w-3.5 text-rose-400" />}
                items={reportDetail.contradictions}
                emptyText="No contradictions detected across retrieved sources."
              />

              <GroundedSectionCard
                title="Unverified Claims"
                icon={<HelpCircle className="h-3.5 w-3.5 text-amber-400" />}
                items={reportDetail.unverified_claims}
                emptyText="No unverified claims logged."
              />

              {/* Analytical Assessment (Explicitly Separated Inferences) */}
              <div className="rounded-lg border border-indigo-500/25 bg-indigo-500/5 p-4">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-indigo-200">
                    <Sparkles className="h-3.5 w-3.5 text-indigo-400" />
                    Analytical Assessment
                  </div>
                  <span className="rounded border border-indigo-400/30 bg-indigo-500/15 px-1.5 py-0.5 font-mono text-[10px] text-indigo-200">
                    INFERENCES ONLY
                  </span>
                </div>
                {reportDetail.analytical_assessment.length === 0 ? (
                  <p className="mt-2 text-xs text-slate-500">
                    No analytical inferences recorded.
                  </p>
                ) : (
                  <ul className="mt-2.5 space-y-2.5 text-xs">
                    {reportDetail.analytical_assessment.map((inf, idx) => (
                      <li
                        key={idx}
                        className="rounded border border-indigo-500/20 bg-obsidian-950/70 p-2.5"
                      >
                        <div className="flex items-start gap-2">
                          <span className="mt-0.5 shrink-0 rounded bg-indigo-500/20 px-1.5 py-0.5 font-mono text-[10px] text-indigo-300">
                            Inference
                          </span>
                          <span className="text-slate-200">{inf.inference}</span>
                        </div>
                        {inf.confidence_note && (
                          <p className="mt-1 text-[11px] italic text-slate-400">
                            {inf.confidence_note}
                          </p>
                        )}
                        <div className="mt-1 font-mono text-[10px] text-slate-500">
                          Based on claim(s): {inf.based_on_claim_ids.join(", ")}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>

            {/* Information Gaps & Limitations + Sources */}
            <div className="grid gap-4 md:grid-cols-2">
              <div className="rounded-lg border border-slate-800/80 bg-obsidian-950/60 p-4">
                <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
                  <Info className="h-3.5 w-3.5 text-slate-400" />
                  Information Gaps &amp; Limitations
                </div>
                {reportDetail.information_gaps_and_limitations.length === 0 ? (
                  <p className="mt-2 text-xs text-slate-500">No gaps noted.</p>
                ) : (
                  <ul className="mt-2 list-disc space-y-1.5 pl-4 text-xs text-slate-300">
                    {reportDetail.information_gaps_and_limitations.map((gap, idx) => (
                      <li key={idx}>{gap}</li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="rounded-lg border border-slate-800/80 bg-obsidian-950/60 p-4">
                <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
                  <Globe className="h-3.5 w-3.5 text-cyan-400" />
                  Sources &amp; Evidence References
                </div>
                {reportDetail.sources_and_evidence_references.length === 0 ? (
                  <p className="mt-2 text-xs text-slate-500">No sources cited.</p>
                ) : (
                  <ul className="mt-2 space-y-2 text-xs">
                    {reportDetail.sources_and_evidence_references.map((src) => (
                      <li key={src.source_id} className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="truncate font-medium text-slate-200">
                            {src.page_title}
                          </div>
                          <a
                            href={src.source_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 text-[11px] text-cyan-400 hover:text-cyan-300"
                          >
                            {src.source_url}
                            <ExternalLink className="h-3 w-3 shrink-0" />
                          </a>
                        </div>
                        <span className="shrink-0 font-mono text-[10px] text-slate-500">
                          {src.is_truncated || src.retrieval_status === "truncated" ? (
                            <span className="text-amber-300">truncated (partial)</span>
                          ) : (
                            src.retrieval_status
                          )}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

function GroundedSectionCard({
  title,
  icon,
  items,
  emptyText,
}: {
  title: string;
  icon: React.ReactNode;
  items: GroundedReportStatement[];
  emptyText?: string;
}) {
  return (
    <div className="rounded-lg border border-slate-800/80 bg-obsidian-950/60 p-4">
      <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
        {icon}
        {title}
      </div>
      {items.length === 0 ? (
        <p className="mt-2 text-xs text-slate-500">{emptyText || "No records."}</p>
      ) : (
        <ul className="mt-2.5 space-y-2 text-xs text-slate-200">
          {items.map((item, idx) => (
            <li
              key={idx}
              className="rounded border border-slate-800/70 bg-obsidian-900/50 p-2.5"
            >
              <p className="leading-relaxed">{item.statement}</p>
              <div className="mt-1 font-mono text-[10px] text-slate-500">
                Claim Ref(s): {item.claim_ids.join(", ")}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
