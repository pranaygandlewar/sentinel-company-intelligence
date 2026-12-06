import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, Menu, Shield } from "lucide-react";
import {
  createInvestigation,
  deleteInvestigation,
  executeInvestigation,
  exportInvestigationReportMarkdown,
  getAiHealth,
  getHealth,
  getInvestigation,
  getInvestigationEvents,
  getInvestigationEvidence,
  getInvestigationReport,
  listInvestigations,
} from "./api/client";
import { DashboardView } from "./components/DashboardView";
import { EvidenceLedgerView } from "./components/EvidenceLedgerView";
import { HistoryView } from "./components/HistoryView";
import { InvestigationLaunchForm } from "./components/InvestigationLaunchForm";
import { InvestigationWorkspace } from "./components/InvestigationWorkspace";
import { SettingsView } from "./components/SettingsView";
import { NavSection, Sidebar } from "./components/Sidebar";
import {
  AIHealthResponse,
  EvidenceRecord,
  HealthResponse,
  InvestigationDetail,
  InvestigationEvent,
  InvestigationReportResponse,
  InvestigationSummary,
  ResearchSource,
} from "./types/investigation";
import { buildReportFilename } from "./utils/format";

export function App() {
  const [section, setSection] = useState<NavSection>("dashboard");
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthChecking, setHealthChecking] = useState(false);
  const [aiHealth, setAiHealth] = useState<AIHealthResponse | null>(null);
  const [aiHealthChecking, setAiHealthChecking] = useState(false);

  const [investigations, setInvestigations] = useState<InvestigationSummary[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<string | null>(null);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const selectedIdRef = useRef<string | null>(null);
  selectedIdRef.current = selectedId;

  const [selectedInvestigation, setSelectedInvestigation] =
    useState<InvestigationDetail | null>(null);
  const [selectedSources, setSelectedSources] = useState<ResearchSource[]>([]);
  const [selectedEvents, setSelectedEvents] = useState<InvestigationEvent[]>([]);
  const [selectedReport, setSelectedReport] =
    useState<InvestigationReportResponse | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  // Active synchronous executions keyed by investigation ID
  const [executingIds, setExecutingIds] = useState<Set<string>>(() => new Set());
  const executingIdsRef = useRef<Set<string>>(new Set());
  const [deletingIds, setDeletingIds] = useState<Set<string>>(() => new Set());
  const deletingIdsRef = useRef<Set<string>>(new Set());
  const [executionErrors, setExecutionErrors] = useState<Record<string, string>>({});

  // Standalone Evidence Ledger view state
  const [ledgerInvestigationId, setLedgerInvestigationId] = useState<string | null>(null);
  const [ledgerRecords, setLedgerRecords] = useState<EvidenceRecord[]>([]);
  const [loadingLedger, setLoadingLedger] = useState(false);
  const [ledgerError, setLedgerError] = useState<string | null>(null);

  const isMountedRef = useRef(true);
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const fetchHealth = useCallback(async () => {
    setHealthChecking(true);
    try {
      const data = await getHealth();
      if (isMountedRef.current) setHealth(data);
    } catch {
      if (isMountedRef.current) setHealth(null);
    } finally {
      if (isMountedRef.current) setHealthChecking(false);
    }
  }, []);

  const fetchAiHealth = useCallback(async () => {
    setAiHealthChecking(true);
    try {
      const data = await getAiHealth();
      if (isMountedRef.current) setAiHealth(data);
    } catch {
      if (isMountedRef.current) setAiHealth(null);
    } finally {
      if (isMountedRef.current) setAiHealthChecking(false);
    }
  }, []);

  const fetchInvestigations = useCallback(async () => {
    setLoadingList(true);
    setListError(null);
    try {
      const data = await listInvestigations();
      if (isMountedRef.current) {
        setInvestigations(data.items);
      }
    } catch (err) {
      if (isMountedRef.current) {
        setListError(
          err instanceof Error ? err.message : "Failed to load investigations from backend."
        );
      }
    } finally {
      if (isMountedRef.current) setLoadingList(false);
    }
  }, []);

  useEffect(() => {
    void fetchHealth();
    void fetchInvestigations();
  }, [fetchHealth, fetchInvestigations]);

  const loadWorkspaceData = useCallback(
    async (
      id: string,
      options: { silent?: boolean; signal?: AbortSignal } = {}
    ) => {
      const { silent = false, signal } = options;
      if (!silent) {
        setLoadingDetail(true);
        setDetailError(null);
      }
      try {
        const [detail, eventsRes, evidenceRes] = await Promise.all([
          getInvestigation(id, signal),
          getInvestigationEvents(id, signal),
          getInvestigationEvidence(id, signal),
        ]);

        let reportData: InvestigationReportResponse | null = null;
        if (detail.status === "completed") {
          try {
            reportData = await getInvestigationReport(id, signal);
          } catch {
            reportData = null;
          }
        }

        if (!isMountedRef.current || selectedIdRef.current !== id) {
          return;
        }

        setSelectedInvestigation({
          ...detail,
          evidence_records: evidenceRes.evidence_records,
        });
        setSelectedSources(evidenceRes.sources);
        setSelectedEvents(eventsRes.events);
        setSelectedReport(reportData);
        setDetailError(null);

        // Keep investigations list synced with latest persisted status/timestamps
        setInvestigations((prev) =>
          prev.map((item) =>
            item.id === id
              ? {
                  id: detail.id,
                  company_name: detail.company_name,
                  website_url: detail.website_url,
                  additional_urls: detail.additional_urls ?? [],
                  status: detail.status,
                  error_code: detail.error_code ?? null,
                  error_message: detail.error_message,
                  created_at: detail.created_at,
                  updated_at: detail.updated_at,
                }
              : item
          )
        );
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        if (!isMountedRef.current || selectedIdRef.current !== id) {
          return;
        }
        if (!silent) {
          setDetailError(
            err instanceof Error ? err.message : "Unable to load investigation details."
          );
          setSelectedInvestigation(null);
          setSelectedSources([]);
          setSelectedEvents([]);
          setSelectedReport(null);
        }
      } finally {
        if (isMountedRef.current && selectedIdRef.current === id && !silent) {
          setLoadingDetail(false);
        }
      }
    },
    []
  );

  const openInvestigationWorkspace = useCallback(
    async (id: string) => {
      selectedIdRef.current = id;
      setSelectedId(id);
      setSection("workspace");
      await loadWorkspaceData(id, { silent: false });
    },
    [loadWorkspaceData]
  );

  const handleExecuteInvestigation = useCallback(
    async (id: string) => {
      if (executingIdsRef.current.has(id)) {
        return;
      }

      const nextSet = new Set(executingIdsRef.current);
      nextSet.add(id);
      executingIdsRef.current = nextSet;
      setExecutingIds(new Set(nextSet));

      setExecutionErrors((prev) => {
        const copy = { ...prev };
        delete copy[id];
        return copy;
      });

      try {
        const result = await executeInvestigation(id);
        if (isMountedRef.current && result.status === "failed" && result.error_message) {
          setExecutionErrors((prev) => ({ ...prev, [id]: result.error_message! }));
        }
      } catch (err) {
        if (isMountedRef.current) {
          const message =
            err instanceof Error
              ? err.message
              : "Connection interrupted while waiting for execution. Refreshed latest backend state.";
          setExecutionErrors((prev) => ({ ...prev, [id]: message }));
        }
      } finally {
        const updatedSet = new Set(executingIdsRef.current);
        updatedSet.delete(id);
        executingIdsRef.current = updatedSet;

        if (isMountedRef.current) {
          setExecutingIds(new Set(updatedSet));
          await fetchInvestigations();
          if (selectedIdRef.current === id) {
            await loadWorkspaceData(id, { silent: true });
          }
        }
      }
    },
    [fetchInvestigations, loadWorkspaceData]
  );

  const handleCreateAndExecute = useCallback(
    async (companyName: string, websiteUrl: string, additionalUrls: string[]) => {
      const created = await createInvestigation({
        company_name: companyName,
        website_url: websiteUrl,
        additional_urls: additionalUrls,
      });

      const summary: InvestigationSummary = {
        id: created.id,
        company_name: created.company_name,
        website_url: created.website_url,
        additional_urls: created.additional_urls ?? [],
        status: created.status,
        error_code: created.error_code ?? null,
        error_message: created.error_message,
        created_at: created.created_at,
        updated_at: created.updated_at,
      };

      setInvestigations((prev) => [summary, ...prev]);
      selectedIdRef.current = created.id;
      setSelectedId(created.id);
      setSelectedInvestigation(created);
      setSelectedSources([]);
      setSelectedEvents([]);
      setSelectedReport(null);
      setDetailError(null);
      setSection("workspace");

      // Trigger full Research -> Verification -> Analysis pipeline in sequence
      void handleExecuteInvestigation(created.id);
    },
    [handleExecuteInvestigation]
  );

  // Poll /events, status, and /evidence while active workspace investigation is running
  const activeIsRunning =
    Boolean(selectedId) &&
    (executingIds.has(selectedId!) ||
      selectedInvestigation?.status === "researching" ||
      selectedInvestigation?.status === "verifying" ||
      selectedInvestigation?.status === "analyzing");

  useEffect(() => {
    if (section !== "workspace" || !selectedId || !activeIsRunning) {
      return;
    }

    const activeId = selectedId;
    let inFlight = false;
    let currentController: AbortController | null = null;

    const runPoll = async () => {
      if (inFlight || selectedIdRef.current !== activeId) return;
      inFlight = true;
      currentController = new AbortController();
      try {
        await loadWorkspaceData(activeId, {
          silent: true,
          signal: currentController.signal,
        });
      } finally {
        inFlight = false;
      }
    };

    void runPoll();
    const timerId = window.setInterval(() => {
      void runPoll();
    }, 1500);

    return () => {
      window.clearInterval(timerId);
      currentController?.abort();
    };
  }, [section, selectedId, activeIsRunning, loadWorkspaceData]);

  // Sync standalone Evidence Ledger tab with selected or latest investigation
  useEffect(() => {
    if (section !== "evidence-ledger") return;

    const targetId =
      ledgerInvestigationId ||
      selectedId ||
      investigations.find(
        (inv) => inv.status === "completed" || inv.status === "verified"
      )?.id ||
      investigations[0]?.id ||
      null;

    if (!targetId) {
      setLedgerRecords([]);
      return;
    }

    if (targetId !== ledgerInvestigationId) {
      setLedgerInvestigationId(targetId);
    }

    const controller = new AbortController();
    setLoadingLedger(true);
    setLedgerError(null);

    getInvestigationEvidence(targetId, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setLedgerRecords(res.evidence_records);
        }
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setLedgerError(
          err instanceof Error ? err.message : "Failed to load evidence records."
        );
        setLedgerRecords([]);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoadingLedger(false);
        }
      });

    return () => controller.abort();
  }, [section, ledgerInvestigationId, selectedId, investigations]);

  const handleDownloadReport = useCallback(async (id: string, companyName: string) => {
    const blob = await exportInvestigationReportMarkdown(id);
    const objectUrl = URL.createObjectURL(blob);
    try {
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = buildReportFilename(companyName);
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
    } finally {
      URL.revokeObjectURL(objectUrl);
    }
  }, []);

  const handleDeleteInvestigation = useCallback(
    async (id: string) => {
      if (deletingIdsRef.current.has(id) || executingIdsRef.current.has(id)) {
        return;
      }

      const nextDeleting = new Set(deletingIdsRef.current);
      nextDeleting.add(id);
      deletingIdsRef.current = nextDeleting;
      setDeletingIds(new Set(nextDeleting));

      try {
        await deleteInvestigation(id);
        if (!isMountedRef.current) return;

        setInvestigations((prev) => prev.filter((item) => item.id !== id));
        setExecutionErrors((prev) => {
          if (!(id in prev)) return prev;
          const copy = { ...prev };
          delete copy[id];
          return copy;
        });

        if (selectedIdRef.current === id) {
          selectedIdRef.current = null;
          setSelectedId(null);
          setSelectedInvestigation(null);
          setSelectedSources([]);
          setSelectedEvents([]);
          setSelectedReport(null);
          setDetailError(null);
          setSection((prev) => (prev === "workspace" ? "dashboard" : prev));
        }

        if (ledgerInvestigationId === id) {
          setLedgerInvestigationId(null);
          setLedgerRecords([]);
          setLedgerError(null);
        }
      } catch (err) {
        if (isMountedRef.current) {
          setListError(
            err instanceof Error ? err.message : "Failed to delete investigation."
          );
        }
      } finally {
        const updatedDeleting = new Set(deletingIdsRef.current);
        updatedDeleting.delete(id);
        deletingIdsRef.current = updatedDeleting;
        if (isMountedRef.current) {
          setDeletingIds(new Set(updatedDeleting));
        }
      }
    },
    [ledgerInvestigationId]
  );

  return (
    <div className="flex h-screen overflow-hidden bg-obsidian-950 text-slate-100">
      <Sidebar
        activeSection={section}
        onNavigate={(target) => setSection(target)}
        apiOnline={health ? health.status === "ok" : false}
        investigationCount={investigations.length}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
      />

      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {/* Mobile Header */}
        <header className="flex shrink-0 items-center justify-between border-b border-slate-800/80 bg-obsidian-950 px-4 py-3 lg:hidden">
          <div className="flex items-center gap-2.5">
            <Shield className="h-5 w-5 text-cyan-400" />
            <span className="text-sm font-semibold tracking-[0.14em]">SENTINEL</span>
          </div>
          <button
            type="button"
            onClick={() => setMobileMenuOpen(true)}
            className="rounded-lg border border-slate-800 p-1.5 text-slate-300 hover:bg-slate-800"
            aria-label="Open navigation menu"
          >
            <Menu className="h-5 w-5" />
          </button>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto">
          <main className="mx-auto w-full max-w-7xl px-4 py-6 sm:px-6 lg:px-8">
          {listError && (
            <div className="mb-6 flex items-center justify-between gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-200">
              <div className="flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 shrink-0 text-rose-400" />
                <span>{listError}</span>
              </div>
              <button
                type="button"
                onClick={() => void fetchInvestigations()}
                className="rounded border border-rose-400/30 px-2.5 py-1 font-medium hover:bg-rose-500/20"
              >
                Retry
              </button>
            </div>
          )}

          {section === "dashboard" && (
            <DashboardView
              investigations={investigations}
              loading={loadingList}
              health={health}
              executingIds={executingIds}
              deletingIds={deletingIds}
              onCreateAndExecute={handleCreateAndExecute}
              onSelectInvestigation={(id) => void openInvestigationWorkspace(id)}
              onDeleteInvestigation={(id) => void handleDeleteInvestigation(id)}
              onViewAllHistory={() => setSection("history")}
            />
          )}

          {section === "new-investigation" && (
            <div className="mx-auto max-w-3xl space-y-6">
              <div className="border-b border-slate-800/80 pb-5">
                <h1 className="text-xl font-semibold text-slate-100">New Investigation</h1>
                <p className="mt-1 text-sm text-slate-400">
                  Register a company target and launch the autonomous Research, Verification,
                  and Analysis pipeline.
                </p>
              </div>
              <InvestigationLaunchForm onSubmit={handleCreateAndExecute} />
            </div>
          )}

          {section === "history" && (
            <HistoryView
              investigations={investigations}
              loading={loadingList}
              executingIds={executingIds}
              deletingIds={deletingIds}
              onSelectInvestigation={(id) => void openInvestigationWorkspace(id)}
              onDeleteInvestigation={(id) => void handleDeleteInvestigation(id)}
              onNewInvestigation={() => setSection("new-investigation")}
            />
          )}

          {section === "evidence-ledger" && (
            <EvidenceLedgerView
              investigations={investigations}
              selectedInvestigationId={ledgerInvestigationId}
              onSelectInvestigationId={(id) => setLedgerInvestigationId(id)}
              records={ledgerRecords}
              loading={loadingLedger}
              error={ledgerError}
            />
          )}

          {section === "settings" && (
            <SettingsView
              health={health}
              checking={healthChecking}
              onRefreshHealth={() => void fetchHealth()}
              aiHealth={aiHealth}
              checkingAi={aiHealthChecking}
              onRefreshAiHealth={() => void fetchAiHealth()}
            />
          )}

          {section === "workspace" && (
            <InvestigationWorkspace
              investigation={selectedInvestigation}
              sources={selectedSources}
              events={selectedEvents}
              reportDetail={selectedReport}
              loading={loadingDetail}
              isExecuting={Boolean(selectedId && executingIds.has(selectedId))}
              error={detailError}
              executionError={selectedId ? executionErrors[selectedId] ?? null : null}
              onBack={() => setSection("dashboard")}
              onRefresh={(id) => void loadWorkspaceData(id, { silent: false })}
              onExecute={(id) => void handleExecuteInvestigation(id)}
              onDownloadReport={handleDownloadReport}
            />
          )}
          </main>
        </div>
      </div>
    </div>
  );
}

export default App;
