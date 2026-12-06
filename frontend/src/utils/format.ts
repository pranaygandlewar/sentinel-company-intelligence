export function formatTimestamp(isoString: string): string {
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) {
    return isoString;
  }
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export function normalizeWebsiteInput(raw: string): string | undefined {
  const trimmed = raw.trim();
  if (!trimmed) {
    return undefined;
  }
  if (/^https?:\/\//i.test(trimmed)) {
    return trimmed;
  }
  // If user omitted scheme and entered a bare domain without spaces, prepend https://
  if (!/\s/.test(trimmed) && trimmed.includes(".")) {
    return `https://${trimmed}`;
  }
  return trimmed;
}

export function isValidHttpUrl(value: string): boolean {
  try {
    const parsed = new URL(value);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return false;
    }
    return Boolean(parsed.hostname && parsed.hostname.includes("."));
  } catch {
    return false;
  }
}

function canonicalComparableUrl(rawUrl: string): string {
  try {
    const parsed = new URL(rawUrl);
    const path = parsed.pathname.replace(/\/+$/, "");
    return `${parsed.protocol.toLowerCase()}//${parsed.host.toLowerCase()}${path}${parsed.search}`;
  } catch {
    return rawUrl.trim();
  }
}

export interface ParsedAdditionalUrlsResult {
  validUrls: string[];
  invalidUrls: string[];
  duplicateCount: number;
}

export function parseAdditionalUrlsInput(
  rawText: string,
  primaryWebsiteUrl?: string
): ParsedAdditionalUrlsResult {
  const tokens = rawText
    .split(/[\r\n,]+/)
    .map((item) =>
      item
        .trim()
        .replace(/^(?:\d+[.)]\s*|[-*•]\s+)/, "")
        .trim()
    )
    .filter(Boolean);

  const validUrls: string[] = [];
  const invalidUrls: string[] = [];
  const seen = new Set<string>();
  let duplicateCount = 0;

  const primaryCanonical = primaryWebsiteUrl
    ? canonicalComparableUrl(primaryWebsiteUrl)
    : null;

  for (const token of tokens) {
    const normalized = normalizeWebsiteInput(token);
    if (!normalized || !isValidHttpUrl(normalized)) {
      invalidUrls.push(token);
      continue;
    }

    const canonical = canonicalComparableUrl(normalized);
    if (seen.has(canonical) || (primaryCanonical && canonical === primaryCanonical)) {
      duplicateCount += 1;
      continue;
    }

    seen.add(canonical);
    validUrls.push(normalized);
  }

  return { validUrls, invalidUrls, duplicateCount };
}

export function formatCategoryLabel(category: string): string {
  if (!category) return "General";
  return category
    .split("_")
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

export function buildReportFilename(companyName: string): string {
  const slug = companyName
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 48);
  return `sentinel-${slug || "company"}-intelligence-report.md`;
}
