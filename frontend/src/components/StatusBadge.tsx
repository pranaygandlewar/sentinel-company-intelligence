import { EvidenceVerdict, InvestigationStatus } from "../types/investigation";

const STATUS_STYLES: Record<
  InvestigationStatus,
  { label: string; classes: string; dot: string; active?: boolean }
> = {
  pending: {
    label: "Pending",
    classes: "bg-amber-500/10 text-amber-300 border-amber-500/25",
    dot: "bg-amber-400",
  },
  researching: {
    label: "Researching",
    classes: "bg-sky-500/10 text-sky-300 border-sky-500/25",
    dot: "bg-sky-400",
    active: true,
  },
  research_completed: {
    label: "Research Done",
    classes: "bg-blue-500/10 text-blue-300 border-blue-500/25",
    dot: "bg-blue-400",
  },
  verifying: {
    label: "Verifying",
    classes: "bg-cyan-500/10 text-cyan-300 border-cyan-500/25",
    dot: "bg-cyan-400",
    active: true,
  },
  verified: {
    label: "Verified",
    classes: "bg-teal-500/10 text-teal-300 border-teal-500/25",
    dot: "bg-teal-400",
  },
  analyzing: {
    label: "Analyzing",
    classes: "bg-indigo-500/10 text-indigo-300 border-indigo-500/25",
    dot: "bg-indigo-400",
    active: true,
  },
  completed: {
    label: "Completed",
    classes: "bg-emerald-500/10 text-emerald-300 border-emerald-500/25",
    dot: "bg-emerald-400",
  },
  failed: {
    label: "Failed",
    classes: "bg-rose-500/10 text-rose-300 border-rose-500/25",
    dot: "bg-rose-400",
  },
};

const VERDICT_STYLES: Record<EvidenceVerdict, string> = {
  Supported: "bg-emerald-500/10 text-emerald-300 border-emerald-500/25",
  Contradicted: "bg-rose-500/10 text-rose-300 border-rose-500/25",
  Unverified: "bg-amber-500/10 text-amber-300 border-amber-500/25",
};

export function StatusBadge({ status }: { status: InvestigationStatus }) {
  const style = STATUS_STYLES[status] ?? STATUS_STYLES.pending;
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium tracking-wide ${style.classes}`}
    >
      <span
        className={`h-1.5 w-1.5 rounded-full ${style.dot} ${
          style.active ? "animate-pulse" : ""
        }`}
      />
      {style.label}
    </span>
  );
}

export function VerdictBadge({ verdict }: { verdict: EvidenceVerdict }) {
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-medium ${VERDICT_STYLES[verdict]}`}
    >
      {verdict}
    </span>
  );
}
