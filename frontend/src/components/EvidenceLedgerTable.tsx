import { Fragment, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  FileCheck2,
} from "lucide-react";
import { EvidenceRecord } from "../types/investigation";
import { formatCategoryLabel, formatTimestamp } from "../utils/format";
import { VerdictBadge } from "./StatusBadge";

interface EvidenceLedgerTableProps {
  records: EvidenceRecord[];
  emptyTitle?: string;
  emptyDescription?: string;
}

export function EvidenceLedgerTable({
  records,
  emptyTitle = "No Evidence Records Logged",
  emptyDescription = "Verified claims will appear here once public sources have been retrieved and evaluated by the Verification Agent.",
}: EvidenceLedgerTableProps) {
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});

  function toggleRow(id: string) {
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  }

  if (records.length === 0) {
    return (
      <div className="rounded-lg border border-dashed border-slate-800 bg-obsidian-950/60 px-6 py-10 text-center">
        <FileCheck2 className="mx-auto h-7 w-7 text-slate-600" />
        <p className="mt-2.5 text-sm font-medium text-slate-300">{emptyTitle}</p>
        <p className="mx-auto mt-1 max-w-lg text-xs leading-relaxed text-slate-500">
          {emptyDescription}
        </p>
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-lg border border-slate-800/80">
      <table className="min-w-full divide-y divide-slate-800/80 text-left text-xs">
        <thead className="bg-obsidian-950 text-[11px] uppercase tracking-wider text-slate-400">
          <tr>
            <th scope="col" className="w-8 px-3 py-3" aria-label="Expand row" />
            <th scope="col" className="px-4 py-3 font-medium">
              Claim / Finding
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              Category
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              Verdict
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              Confidence
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              Primary Source
            </th>
            <th scope="col" className="px-4 py-3 font-medium">
              Verified
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-800/70 bg-obsidian-900/50">
          {records.map((record) => {
            const isExpanded = Boolean(expandedIds[record.id]);
            const supportCount = record.supporting_evidence?.length ?? 0;
            const conflictCount = record.contradicting_evidence?.length ?? 0;
            const primaryPreview =
              record.supporting_evidence?.[0]?.excerpt ||
              record.contradicting_evidence?.[0]?.excerpt ||
              record.evidence_excerpt;

            return (
              <Fragment key={record.id}>
                <tr
                  onClick={() => toggleRow(record.id)}
                  className="cursor-pointer align-top transition-colors hover:bg-slate-800/40"
                >
                  <td className="px-3 py-3.5 text-slate-400">
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        toggleRow(record.id);
                      }}
                      aria-label={isExpanded ? "Collapse evidence" : "Expand evidence"}
                      className="rounded p-0.5 hover:bg-slate-800 hover:text-slate-200"
                    >
                      {isExpanded ? (
                        <ChevronDown className="h-4 w-4" />
                      ) : (
                        <ChevronRight className="h-4 w-4" />
                      )}
                    </button>
                  </td>
                  <td className="max-w-md px-4 py-3.5 text-slate-200">
                    <div className="font-medium leading-relaxed">{record.claim}</div>
                    {!isExpanded && primaryPreview && (
                      <p className="mt-1.5 line-clamp-2 border-l-2 border-slate-700 pl-2 text-[11px] italic leading-relaxed text-slate-400">
                        &ldquo;{primaryPreview}&rdquo;
                      </p>
                    )}
                    <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                      <span>{supportCount} supporting excerpt(s)</span>
                      {conflictCount > 0 && (
                        <span className="text-rose-400">
                          · {conflictCount} contradicting excerpt(s)
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5">
                    <span className="rounded border border-slate-800 bg-obsidian-950 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                      {formatCategoryLabel(record.category)}
                    </span>
                  </td>
                  <td className="px-4 py-3.5">
                    <VerdictBadge verdict={record.verdict} />
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5 font-mono text-slate-300">
                    {Math.round(record.confidence_score * 100)}%
                  </td>
                  <td className="px-4 py-3.5">
                    {record.source_url ? (
                      <>
                        <div className="max-w-[180px] truncate font-medium text-slate-200">
                          {record.source_name || record.source_url}
                        </div>
                        <a
                          href={record.source_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(e) => e.stopPropagation()}
                          className="mt-0.5 inline-flex items-center gap-1 text-[11px] text-cyan-400 hover:text-cyan-300"
                        >
                          Open source
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      </>
                    ) : (
                      <span className="text-slate-500">No grounded source</span>
                    )}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5 font-mono text-[11px] text-slate-400">
                    {formatTimestamp(record.verified_at || record.created_at)}
                  </td>
                </tr>

                {isExpanded && (
                  <tr className="bg-obsidian-950/90">
                    <td colSpan={7} className="px-6 py-4">
                      <div className="space-y-3">
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                          <span className="font-mono">Claim ID: {record.id}</span>
                          <span>
                            Confidence: {(record.confidence_score * 100).toFixed(0)}%
                          </span>
                        </div>

                        {supportCount === 0 && conflictCount === 0 ? (
                          <div className="rounded-lg border border-amber-500/20 bg-amber-500/5 px-3.5 py-2.5 text-xs text-amber-200/90">
                            No context-complete supporting or contradicting excerpts were
                            grounded in the retrieved sources. This claim remains unverified.
                          </div>
                        ) : (
                          <div className="grid gap-3 md:grid-cols-2">
                            {supportCount > 0 && (
                              <div className="space-y-2 rounded-lg border border-emerald-500/20 bg-emerald-500/5 p-3">
                                <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-emerald-300">
                                  <CheckCircle2 className="h-3.5 w-3.5" />
                                  Supporting Evidence ({supportCount})
                                </div>
                                {record.supporting_evidence.map((ref, idx) => (
                                  <div
                                    key={`${ref.source_id}-${idx}`}
                                    className="rounded border border-slate-800/80 bg-obsidian-950/80 p-2.5"
                                  >
                                    <blockquote className="border-l-2 border-emerald-500/50 pl-2.5 text-xs italic text-slate-300">
                                      &ldquo;{ref.excerpt}&rdquo;
                                    </blockquote>
                                    <div className="mt-1.5 flex items-center justify-between gap-2 text-[11px]">
                                      <span className="truncate text-slate-400">
                                        {ref.source_name}
                                      </span>
                                      <a
                                        href={ref.source_url}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        className="inline-flex shrink-0 items-center gap-1 text-cyan-400 hover:text-cyan-300"
                                      >
                                        Source
                                        <ExternalLink className="h-3 w-3" />
                                      </a>
                                    </div>
                                  </div>
                                ))}
                              </div>
                            )}

                            {conflictCount > 0 && (
                              <div className="space-y-2 rounded-lg border border-rose-500/25 bg-rose-500/5 p-3">
                                <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-rose-300">
                                  <AlertTriangle className="h-3.5 w-3.5" />
                                  Contradicting Evidence ({conflictCount})
                                </div>
                                {record.contradicting_evidence.map((ref, idx) => (
                                  <div
                                    key={`${ref.source_id}-${idx}`}
                                    className="rounded border border-slate-800/80 bg-obsidian-950/80 p-2.5"
                                  >
                                    <blockquote className="border-l-2 border-rose-500/60 pl-2.5 text-xs italic text-slate-300">
                                      &ldquo;{ref.excerpt}&rdquo;
                                    </blockquote>
                                    <div className="mt-1.5 flex items-center justify-between gap-2 text-[11px]">
                                      <span className="truncate text-slate-400">
                                        {ref.source_name}
                                      </span>
                                      <a
                                        href={ref.source_url}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        className="inline-flex shrink-0 items-center gap-1 text-cyan-400 hover:text-cyan-300"
                                      >
                                        Source
                                        <ExternalLink className="h-3 w-3" />
                                      </a>
                                    </div>
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
