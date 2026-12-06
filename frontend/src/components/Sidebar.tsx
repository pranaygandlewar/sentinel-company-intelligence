import {
  FileCheck2,
  History,
  LayoutDashboard,
  PlusCircle,
  Settings,
  Shield,
  X,
} from "lucide-react";

export type NavSection =
  | "dashboard"
  | "new-investigation"
  | "history"
  | "evidence-ledger"
  | "settings"
  | "workspace";

interface SidebarProps {
  activeSection: NavSection;
  onNavigate: (section: Exclude<NavSection, "workspace">) => void;
  apiOnline: boolean | null;
  investigationCount: number;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

const NAV_ITEMS: Array<{
  id: Exclude<NavSection, "workspace">;
  label: string;
  icon: typeof LayoutDashboard;
}> = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "new-investigation", label: "New Investigation", icon: PlusCircle },
  { id: "history", label: "Investigation History", icon: History },
  { id: "evidence-ledger", label: "Evidence Ledger", icon: FileCheck2 },
  { id: "settings", label: "Settings", icon: Settings },
];

export function Sidebar({
  activeSection,
  onNavigate,
  apiOnline,
  investigationCount,
  mobileOpen,
  onCloseMobile,
}: SidebarProps) {
  const content = (
    <div className="flex h-full w-64 flex-col overflow-hidden border-r border-slate-800/80 bg-obsidian-950">
      {/* Branding */}
      <div className="flex items-center justify-between border-b border-slate-800/80 px-5 py-4">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-500/10 text-cyan-400">
            <Shield className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-sm font-semibold tracking-[0.14em] text-slate-100">
                SENTINEL
              </span>
              <span className="rounded border border-slate-700/80 bg-slate-800/70 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                v0.2
              </span>
            </div>
            <p className="text-[11px] text-slate-400">Company Intelligence Ops</p>
          </div>
        </div>
        <button
          type="button"
          onClick={onCloseMobile}
          className="rounded-md p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-200 lg:hidden"
          aria-label="Close navigation menu"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Navigation */}
      <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4" aria-label="Primary navigation">
        <div className="px-2.5 pb-2 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
          Operations
        </div>
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive =
            activeSection === item.id ||
            (item.id === "history" && activeSection === "workspace");
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                onNavigate(item.id);
                onCloseMobile();
              }}
              className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                isActive
                  ? "border border-cyan-500/25 bg-cyan-500/10 text-cyan-300"
                  : "border border-transparent text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
              }`}
            >
              <span className="flex items-center gap-2.5">
                <Icon className="h-4 w-4 shrink-0" />
                {item.label}
              </span>
              {item.id === "history" && investigationCount > 0 && (
                <span className="rounded bg-slate-800/90 px-1.5 py-0.5 font-mono text-[11px] text-slate-300">
                  {investigationCount}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      {/* Footer status */}
      <div className="border-t border-slate-800/80 p-4">
        <div className="rounded-lg border border-slate-800/90 bg-obsidian-900 px-3 py-2.5">
          <div className="flex items-center justify-between text-xs">
            <span className="text-slate-400">API Engine</span>
            <span className="inline-flex items-center gap-1.5 font-mono text-[11px]">
              <span
                className={`h-2 w-2 rounded-full ${
                  apiOnline === true
                    ? "bg-emerald-400"
                    : apiOnline === false
                      ? "bg-rose-400"
                      : "bg-slate-500"
                }`}
              />
              <span
                className={
                  apiOnline === true
                    ? "text-emerald-300"
                    : apiOnline === false
                      ? "text-rose-300"
                      : "text-slate-400"
                }
              >
                {apiOnline === true ? "Online" : apiOnline === false ? "Offline" : "Checking"}
              </span>
            </span>
          </div>
          <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">
            3-Agent Pipeline · Zero-Fabrication Policy
          </p>
        </div>
      </div>
    </div>
  );

  return (
    <>
      <aside className="hidden h-full lg:block lg:shrink-0">{content}</aside>
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/70 backdrop-blur-sm"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <aside className="relative z-10 h-full">{content}</aside>
        </div>
      )}
    </>
  );
}
