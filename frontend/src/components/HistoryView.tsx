import { useMemo, useState } from "react";
import { ArrowUpRight, Globe, Loader2, Search } from "lucide-react";
import { InvestigationSummary } from "../types/investigation";
import { formatTimestamp } from "../utils/format";
import { DeleteInvestigationButton } from "./DeleteInvestigationButton";
import { StatusBadge } from "./StatusBadge";

interface HistoryViewProps {
  investigations: InvestigationSummary[];
  loading: boolean;
  executingIds: Set<string>;
  deletingIds: Set<string>;
  onSelectInvestigation: (id: string) => void;
  onDeleteInvestigation: (id: string) => void;
  onNewInvestigation: () => void;
}

export function HistoryView({
  investigations,
  loading,
  executingIds,
  deletingIds,
  onSelectInvestigation,
  onDeleteInvestigation,
  onNewInvestigation,
}: HistoryViewProps) {
  const [search, setSearch] = useState("");

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return investigations;
    return investigations.filter(
      (item) =>
        item.company_name.toLowerCase().includes(q) ||
        (item.website_url && item.website_url.toLowerCase().includes(q)) ||
        item.id.toLowerCase().includes(q) ||
        item.status.toLowerCase().includes(q)
    );
  }, [investigations, search]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-slate-800/80 pb-5">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">Investigation History</h1>
          <p className="mt-1 text-sm text-slate-400">
            All persisted company intelligence dossiers retrieved from the SENTINEL database.
          </p>
        </div>

        <button
          type="button"
          onClick={onNewInvestigation}
          className="rounded-lg border border-cyan-500/30 bg-cyan-500/15 px-3.5 py-2 text-xs font-medium text-cyan-200 transition-colors hover:bg-cyan-500/25"
        >
          New Investigation
        </button>
      </div>

      <div className="panel-surface rounded-xl p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="relative w-full sm:w-80">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search company, website, status, or ID..."
              className="w-full rounded-lg border border-slate-800 bg-obsidian-950 py-2 pl-8 pr-3 text-xs text-slate-200 placeholder:text-slate-600 focus:border-cyan-500/60 focus:outline-none"
            />
          </div>
          <span className="font-mono text-xs text-slate-500">
            Showing {filtered.length} of {investigations.length}
          </span>
        </div>

        {loading ? (
          <div className="h-40 animate-pulse rounded-lg border border-slate-800 bg-obsidian-950" />
        ) : filtered.length === 0 ? (
          <div className="rounded-lg border border-dashed border-slate-800 bg-obsidian-950/60 py-10 text-center text-xs text-slate-500">
            {investigations.length === 0
              ? "No investigations created yet."
              : "No investigations match your search."}
          </div>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-slate-800/80">
            <table className="min-w-full divide-y divide-slate-800/80 text-left text-xs">
              <thead className="bg-obsidian-950 text-[11px] uppercase tracking-wider text-slate-400">
                <tr>
                  <th className="px-4 py-3 font-medium">Company</th>
                  <th className="px-4 py-3 font-medium">Website</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium">Created</th>
                  <th className="px-4 py-3 font-medium">Completed</th>
                  <th className="px-4 py-3 font-medium text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 bg-obsidian-900/50">
                {filtered.map((item) => {
                  const isRunning = executingIds.has(item.id);
                  const isDeleting = deletingIds.has(item.id);
                  const completedDate =
                    item.status === "completed" ? formatTimestamp(item.updated_at) : "—";
                  return (
                    <tr
                      key={item.id}
                      onClick={() => onSelectInvestigation(item.id)}
                      className="cursor-pointer transition-colors hover:bg-slate-800/40"
                    >
                      <td className="px-4 py-3.5 font-medium text-slate-100">
                        {item.company_name}
                      </td>
                      <td className="px-4 py-3.5 text-slate-400">
                        <span className="inline-flex items-center gap-1.5">
                          <Globe className="h-3 w-3 shrink-0 text-slate-500" />
                          <span className="max-w-xs truncate">{item.website_url ?? "—"}</span>
                        </span>
                      </td>
                      <td className="px-4 py-3.5">
                        <div className="inline-flex items-center gap-2">
                          <StatusBadge status={item.status} />
                          {isRunning && (
                            <Loader2 className="h-3.5 w-3.5 animate-spin text-cyan-400" />
                          )}
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 font-mono text-[11px] text-slate-400">
                        {formatTimestamp(item.created_at)}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 font-mono text-[11px] text-slate-400">
                        {completedDate}
                      </td>
                      <td className="px-4 py-3.5 text-right">
                        <div className="inline-flex items-center justify-end gap-2">
                          <span className="inline-flex items-center gap-1 text-cyan-400">
                            Open
                            <ArrowUpRight className="h-3.5 w-3.5" />
                          </span>
                          <DeleteInvestigationButton
                            companyName={item.company_name}
                            isDeleting={isDeleting}
                            disabled={isRunning}
                            onConfirmDelete={() => onDeleteInvestigation(item.id)}
                          />
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
