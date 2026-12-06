import { FormEvent, useState } from "react";
import { AlertCircle, ArrowRight, Building2, Globe, Loader2 } from "lucide-react";
import { isValidHttpUrl, normalizeWebsiteInput } from "../utils/format";

interface InvestigationLaunchFormProps {
  onSubmit: (companyName: string, websiteUrl: string) => Promise<void>;
  compact?: boolean;
}

export function InvestigationLaunchForm({
  onSubmit,
  compact = false,
}: InvestigationLaunchFormProps) {
  const [companyName, setCompanyName] = useState("");
  const [websiteUrl, setWebsiteUrl] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    setError(null);

    const trimmedName = companyName.trim();
    if (!trimmedName) {
      setError("Enter a company name to initiate an investigation.");
      return;
    }

    const normalizedUrl = normalizeWebsiteInput(websiteUrl);
    if (!normalizedUrl) {
      setError("Enter the company's official website URL (e.g., https://company.com).");
      return;
    }

    if (!isValidHttpUrl(normalizedUrl)) {
      setError("Enter a valid public HTTP or HTTPS website URL (e.g., https://company.com).");
      return;
    }

    setSubmitting(true);
    try {
      await onSubmit(trimmedName, normalizedUrl);
      setCompanyName("");
      setWebsiteUrl("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create investigation.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form
      onSubmit={handleSubmit}
      className={`panel-surface rounded-xl ${compact ? "p-5" : "p-6"}`}
    >
      <div className="mb-4 flex items-start justify-between gap-4">
        <div>
          <h2 className="text-base font-semibold text-slate-100">
            Launch Target Investigation
          </h2>
          <p className="mt-1 text-xs text-slate-400">
            Creates a persisted dossier and executes the autonomous Research, Verification, and
            Analysis agents sequentially.
          </p>
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <label
            htmlFor="company-name-input"
            className="mb-1.5 block text-xs font-medium text-slate-300"
          >
            Company Name <span className="text-cyan-400">*</span>
          </label>
          <div className="relative">
            <Building2 className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
            <input
              id="company-name-input"
              type="text"
              value={companyName}
              onChange={(e) => setCompanyName(e.target.value)}
              placeholder="e.g., Stripe, Anthropic, Linear"
              maxLength={200}
              disabled={submitting}
              className="w-full rounded-lg border border-slate-800 bg-obsidian-950 py-2.5 pl-9 pr-3 text-sm text-slate-100 placeholder:text-slate-600 focus:border-cyan-500/60 focus:outline-none focus:ring-1 focus:ring-cyan-500/40 disabled:opacity-60"
            />
          </div>
        </div>

        <div>
          <label
            htmlFor="company-website-input"
            className="mb-1.5 block text-xs font-medium text-slate-300"
          >
            Company Website <span className="text-cyan-400">*</span>
          </label>
          <div className="relative">
            <Globe className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
            <input
              id="company-website-input"
              type="text"
              value={websiteUrl}
              onChange={(e) => setWebsiteUrl(e.target.value)}
              placeholder="https://company.com"
              maxLength={500}
              disabled={submitting}
              className="w-full rounded-lg border border-slate-800 bg-obsidian-950 py-2.5 pl-9 pr-3 text-sm text-slate-100 placeholder:text-slate-600 focus:border-cyan-500/60 focus:outline-none focus:ring-1 focus:ring-cyan-500/40 disabled:opacity-60"
            />
          </div>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="mt-4 flex items-center gap-2 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-200"
        >
          <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
          <span>{error}</span>
        </div>
      )}

      <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-slate-800/80 pt-4">
        <span className="text-[11px] text-slate-500">
          Creates via <code className="font-mono text-slate-400">POST /api/investigations</code>{" "}
          and runs <code className="font-mono text-slate-400">/execute</code>
        </span>
        <button
          type="submit"
          disabled={submitting}
          className="inline-flex items-center gap-2 rounded-lg border border-cyan-400/30 bg-cyan-500/15 px-4 py-2 text-sm font-medium text-cyan-200 transition-colors hover:bg-cyan-500/25 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {submitting ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              Creating &amp; Launching...
            </>
          ) : (
            <>
              Start Investigation
              <ArrowRight className="h-4 w-4" />
            </>
          )}
        </button>
      </div>
    </form>
  );
}
