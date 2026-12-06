import { FormEvent, useMemo, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Building2,
  Globe,
  Link2,
  Loader2,
} from "lucide-react";
import {
  isValidHttpUrl,
  normalizeWebsiteInput,
  parseAdditionalUrlsInput,
} from "../utils/format";

interface InvestigationLaunchFormProps {
  onSubmit: (
    companyName: string,
    websiteUrl: string,
    additionalUrls: string[]
  ) => Promise<void>;
  compact?: boolean;
}

export function InvestigationLaunchForm({
  onSubmit,
  compact = false,
}: InvestigationLaunchFormProps) {
  const [companyName, setCompanyName] = useState("");
  const [websiteUrl, setWebsiteUrl] = useState("");
  const [additionalUrlsText, setAdditionalUrlsText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const normalizedPrimary = useMemo(
    () => normalizeWebsiteInput(websiteUrl),
    [websiteUrl]
  );

  const parsedAdditional = useMemo(
    () => parseAdditionalUrlsInput(additionalUrlsText, normalizedPrimary),
    [additionalUrlsText, normalizedPrimary]
  );

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting) return;
    setError(null);

    const trimmedName = companyName.trim();
    if (!trimmedName) {
      setError("Enter a company name to initiate an investigation.");
      return;
    }

    if (!normalizedPrimary) {
      setError("Enter the company's official website URL (e.g., https://company.com).");
      return;
    }

    if (!isValidHttpUrl(normalizedPrimary)) {
      setError("Enter a valid public HTTP or HTTPS website URL (e.g., https://company.com).");
      return;
    }

    if (parsedAdditional.invalidUrls.length > 0) {
      setError(
        `Invalid additional public URL(s): ${parsedAdditional.invalidUrls.join(", ")}. Enter valid HTTP or HTTPS URLs.`
      );
      return;
    }

    setSubmitting(true);
    try {
      await onSubmit(trimmedName, normalizedPrimary, parsedAdditional.validUrls);
      setCompanyName("");
      setWebsiteUrl("");
      setAdditionalUrlsText("");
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

      {/* Clearly visible Additional Public URLs section */}
      <div className="mt-4 rounded-lg border border-slate-800/80 bg-obsidian-950/60 p-3.5">
        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
          <label
            htmlFor="additional-urls-input"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-200"
          >
            <Link2 className="h-3.5 w-3.5 text-cyan-400" />
            Additional Public URLs <span className="text-slate-500">(optional)</span>
          </label>
          <div className="flex items-center gap-2 font-mono text-[11px]">
            <span className="rounded border border-slate-800 bg-obsidian-900 px-2 py-0.5 text-cyan-300">
              {parsedAdditional.validUrls.length} valid URL(s)
            </span>
            {parsedAdditional.duplicateCount > 0 && (
              <span className="text-slate-500">
                {parsedAdditional.duplicateCount} duplicate(s) removed
              </span>
            )}
            {parsedAdditional.invalidUrls.length > 0 && (
              <span className="rounded border border-rose-500/30 bg-rose-500/10 px-2 py-0.5 text-rose-300">
                {parsedAdditional.invalidUrls.length} invalid
              </span>
            )}
          </div>
        </div>

        <textarea
          id="additional-urls-input"
          rows={3}
          value={additionalUrlsText}
          onChange={(e) => setAdditionalUrlsText(e.target.value)}
          placeholder={"https://company.com/about\nhttps://company.com/investors\nhttps://www.sec.gov/Archives/..."}
          disabled={submitting}
          className="w-full rounded-lg border border-slate-800 bg-obsidian-950 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-600 focus:border-cyan-500/60 focus:outline-none focus:ring-1 focus:ring-cyan-500/40 disabled:opacity-60"
        />
        <p className="mt-1.5 text-[11px] text-slate-400">
          Enter one public URL per line (numbered lists, bullets, and comma-separated URLs are
          automatically parsed). Used alongside the homepage or as fallback if a homepage denies
          automated access.
        </p>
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
