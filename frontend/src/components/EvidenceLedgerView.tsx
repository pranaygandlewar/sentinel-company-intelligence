import { useMemo, useState } from "react";
import { Filter, ShieldAlert } from "lucide-react";
import {
  EvidenceRecord,
  EvidenceVerdict,
  InvestigationSummary,
} from "../types/investigation";
import { EvidenceLedgerTable } from "./EvidenceLedgerTable";

interface EvidenceLedgerViewProps {
  investigations: InvestigationSummary[];
  selectedInvestigationId: string | null;
  onSelectInvestigationId: (id: string) => void;
  records: EvidenceRecord[];
  loading: boolean;
  error: string | null;
}

const VERDICT_FILTERS: Array<"All" | EvidenceVerdict> = [
  "All",
  "Supported",
  "Contradicted",
  "Unverified",
];

export function EvidenceLedgerView({
  investigations,
  selectedInvestigationId,
  onSelectInvestigationId,
  records,
  loading,
  error,
}: EvidenceLedgerViewProps) {
  const [verdictFilter, setVerdictFilter] = useState<"All" | EvidenceVerdict>("All");
  const [query, setQuery] = useState("");

  const filteredRecords = useMemo(() => {
    return records.filter((record) => {
      if (verdictFilter !== "All" && record.verdict !== verdictFilter) {
        return false;
      }
      if (query.trim()) {
        const needle = query.toLowerCase();
        return (
          record.claim.toLowerCase().includes(needle) ||
          record.category.toLowerCase().includes(needle) ||
          record.source_name.toLowerCase().includes(needle) ||
          record.evidence_excerpt.toLowerCase().includes(needle)
        );
      }
      return true;
    });
  }, [records, verdictFilter, query]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-slate-800/80 pb-5">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">SENTINEL Evidence Ledger</h1>
          <p className="mt-1 text-sm text-slate-400">
            Auditable claim-to-source ledger. Click any claim row to inspect grounded
            supporting and contradicting source excerpts.
          </p>
        </div>

        {investigations.length > 0 && (
          <div className="w-full sm:w-72">
            <label
              htmlFor="ledger-investigation-select"
              className="mb-1 block text-[11px] font-medium uppercase tracking-wider text-slate-500"
            >
              Target Dossier
            </label>
            <select
              id="ledger-investigation-select"
              value={selectedInvestigationId ?? ""}
              onChange={(e) => {
                if (e.target.value) {
                  onSelectInvestigationId(e.target.value);
                }
              }}
              className="w-full rounded-lg border border-slate-800 bg-obsidian-900 px-3 py-2 text-xs text-slate-200 focus:border-cyan-500/60 focus:outline-none"
            >
              {!selectedInvestigationId && <option value="">Select an investigation...</option>}
              {investigations.map((inv) => (
                <option key={inv.id} value={inv.id}>
                  {inv.company_name} ({inv.status})
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      <div className="panel-surface rounded-xl p-5">
        <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 inline-flex items-center gap-1 text-xs text-slate-400">
              <Filter className="h-3.5 w-3.5" />
              Verdict:
            </span>
            {VERDICT_FILTERS.map((filter) => (
              <button
                key={filter}
                type="button"
                onClick={() => setVerdictFilter(filter)}
                className={`rounded-md border px-2.5 py-1 text-xs font-medium transition-colors ${
                  verdictFilter === filter
                    ? "border-cyan-500/40 bg-cyan-500/15 text-cyan-200"
                    : "border-slate-800 bg-obsidian-950 text-slate-400 hover:text-slate-200"
                }`}
              >
                {filter}
              </button>
            ))}
          </div>

          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter claims, categories, or sources..."
            className="w-full rounded-lg border border-slate-800 bg-obsidian-950 px-3 py-1.5 text-xs text-slate-200 placeholder:text-slate-600 focus:border-cyan-500/60 focus:outline-none sm:w-64"
          />
        </div>

        {error && (
          <div className="mb-4 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-200">
            {error}
          </div>
        )}

        {loading ? (
          <div className="h-44 animate-pulse rounded-lg border border-slate-800 bg-obsidian-950" />
        ) : (
          <EvidenceLedgerTable
            records={filteredRecords}
            emptyTitle={
              selectedInvestigationId
                ? "No Evidence Records for Selected Dossier"
                : "No Dossier Selected"
            }
            emptyDescription="SENTINEL strictly prohibits fabricated sources or placeholder findings. Run an investigation through Verification to populate its Evidence Ledger."
          />
        )}

        <div className="mt-4 flex items-center gap-2 text-[11px] text-slate-500">
          <ShieldAlert className="h-3.5 w-3.5 text-cyan-400" />
          <span>
            Supported schema fields: Claim · Category · Verdict (Supported / Contradicted /
            Unverified) · Confidence Score · Supporting &amp; Contradicting Excerpts · Timestamp
          </span>
        </div>
      </div>
    </div>
  );
}
