"""HTML parsing, boilerplate removal, fact extraction, and relevant-page discovery."""

from dataclasses import dataclass, field
import hashlib
import re
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup, Comment

from app.core.url_security import (
    URLSecurityError,
    is_same_site_host,
    validate_and_normalize_url,
)

_IGNORED_EXTENSIONS = (
    ".pdf",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".ico",
    ".css",
    ".js",
    ".mjs",
    ".json",
    ".xml",
    ".zip",
    ".tar",
    ".gz",
    ".mp4",
    ".mp3",
    ".woff",
    ".woff2",
    ".ttf",
)

_HIGH_PRIORITY_GROUPS: tuple[tuple[tuple[str, ...], int], ...] = (
    (("about", "who-we-are", "overview", "story"), 100),
    (("company", "mission"), 95),
    (("products", "product"), 80),
    (("services", "service"), 78),
    (("solutions", "solution"), 78),
    (("platform",), 70),
    (("team", "leadership", "founders", "people"), 65),
    (("contact",), 55),
    (("press", "newsroom"), 45),
    (("careers",), 40),
)

_LOW_PRIORITY_KEYWORDS = (
    "login",
    "signin",
    "sign-in",
    "signup",
    "sign-up",
    "register",
    "privacy",
    "terms",
    "cookie",
    "legal",
    "wp-json",
    "feed",
)

_NOISE_TAGS = (
    "script",
    "style",
    "noscript",
    "svg",
    "iframe",
    "nav",
    "header",
    "footer",
    "aside",
    "form",
)


@dataclass(slots=True)
class CandidateLink:
    """Discovered internal URL with priority score for crawling."""

    url: str
    score: int
    label: str = ""


@dataclass(slots=True)
class ExtractedPageContent:
    """Structured content extracted from a retrieved HTML document."""

    page_title: str
    meta_description: str | None
    headings: list[str] = field(default_factory=list)
    extracted_text: str = ""
    extracted_facts: list[str] = field(default_factory=list)
    content_hash: str = ""
    discovered_links: list[CandidateLink] = field(default_factory=list)


def _clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _score_link(normalized_url: str, anchor_text: str) -> int:
    parsed = urlparse(normalized_url)
    path_lower = parsed.path.lower()
    text_lower = anchor_text.lower()
    combined = f"{path_lower} {text_lower}"

    if any(bad in combined for bad in _LOW_PRIORITY_KEYWORDS):
        return -10

    score = 10
    for keywords, weight in _HIGH_PRIORITY_GROUPS:
        if any(kw in path_lower for kw in keywords):
            score += weight
        elif any(kw in text_lower for kw in keywords):
            score += int(weight * 0.8)

    # Slightly prefer concise top-level paths over deeply nested paths
    depth = len([seg for seg in parsed.path.split("/") if seg])
    score -= min(depth * 3, 15)
    return score


def _extract_candidate_links(
    soup: BeautifulSoup,
    base_url: str,
) -> list[CandidateLink]:
    base_host = (urlparse(base_url).hostname or "").lower()
    candidates_by_url: dict[str, CandidateLink] = {}

    for anchor in soup.find_all("a", href=True):
        raw_href = str(anchor.get("href", "")).strip()
        if not raw_href or raw_href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue

        joined = urljoin(base_url, raw_href)
        try:
            normalized = validate_and_normalize_url(joined)
        except URLSecurityError:
            continue

        parsed = urlparse(normalized)
        candidate_host = (parsed.hostname or "").lower()
        if not candidate_host or not is_same_site_host(candidate_host, base_host):
            continue

        if parsed.path.lower().endswith(_IGNORED_EXTENSIONS):
            continue

        if normalized == base_url:
            continue

        label = _clean_whitespace(anchor.get_text(" ", strip=True))[:120]
        score = _score_link(normalized, label)
        if score <= 0:
            continue

        existing = candidates_by_url.get(normalized)
        if existing is None or score > existing.score:
            candidates_by_url[normalized] = CandidateLink(
                url=normalized,
                score=score,
                label=label,
            )

    return sorted(candidates_by_url.values(), key=lambda item: (-item.score, item.url))


def extract_html_content(
    html: str,
    base_url: str,
    *,
    max_extracted_chars: int = 20_000,
) -> ExtractedPageContent:
    """Extract clean metadata, headings, text, grounded facts, and prioritized links."""
    soup = BeautifulSoup(html or "", "html.parser")

    # Discover navigation & page links before stripping nav/header/footer elements
    discovered_links = _extract_candidate_links(soup, base_url)

    # Extract page title and meta description before decomposing nodes
    title_text = ""
    if soup.title and soup.title.string:
        title_text = _clean_whitespace(soup.title.string)
    if not title_text:
        og_title = soup.find("meta", attrs={"property": "og:title"})
        if og_title and og_title.get("content"):
            title_text = _clean_whitespace(str(og_title["content"]))

    meta_description: str | None = None
    meta_tag = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    if not meta_tag:
        meta_tag = soup.find("meta", attrs={"property": "og:description"})
    if meta_tag and meta_tag.get("content"):
        cleaned_meta = _clean_whitespace(str(meta_tag["content"]))
        if cleaned_meta:
            meta_description = cleaned_meta[:600]

    # Remove comments and non-content boilerplate tags
    for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
        comment.extract()

    for tag_name in _NOISE_TAGS:
        for node in soup.find_all(tag_name):
            node.decompose()

    for hidden in soup.find_all(attrs={"aria-hidden": "true"}):
        hidden.decompose()
    for nav_role in soup.find_all(attrs={"role": "navigation"}):
        nav_role.decompose()

    content_root = soup.find("main") or soup.find("article")
    if content_root is None or len(_clean_whitespace(content_root.get_text(" ", strip=True))) < 80:
        content_root = soup.body or soup

    # Extract unique headings (resilient to unclosed heading tags swallowing block children)
    headings: list[str] = []
    seen_headings: set[str] = set()
    block_children = {"p", "div", "section", "article", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6"}
    for h_tag in content_root.find_all(["h1", "h2", "h3"]):
        if h_tag.find(block_children) is not None:
            # Only take text up to the first block child
            direct_parts: list[str] = []
            for child in h_tag.contents:
                if getattr(child, "name", None) in block_children:
                    break
                direct_parts.append(
                    child.get_text(" ", strip=True) if hasattr(child, "get_text") else str(child)
                )
            h_text = _clean_whitespace(" ".join(direct_parts))
        else:
            h_text = _clean_whitespace(h_tag.get_text(" ", strip=True))
        if h_text and h_text.lower() not in seen_headings:
            seen_headings.add(h_text.lower())
            headings.append(h_text[:200])
            if len(headings) >= 25:
                break

    if not title_text and headings:
        title_text = headings[0]

    # Extract meaningful text blocks and deduplicate repeated lines
    raw_text = content_root.get_text(separator="\n")
    lines: list[str] = []
    seen_lines: set[str] = set()
    for raw_line in raw_text.splitlines():
        cleaned = _clean_whitespace(raw_line)
        if len(cleaned) < 2:
            continue
        if cleaned.lower() in seen_lines:
            continue
        seen_lines.add(cleaned.lower())
        lines.append(cleaned)

    extracted_text = "\n".join(lines)[:max_extracted_chars].strip()

    # Extract strictly verbatim factual snippets from paragraphs/list items & meta description
    facts: list[str] = []
    seen_facts: set[str] = set()
    if meta_description:
        facts.append(meta_description)
        seen_facts.add(meta_description.lower())

    for block in content_root.find_all(["p", "li"]):
        sentence_text = _clean_whitespace(block.get_text(" ", strip=True))
        if 40 <= len(sentence_text) <= 320 and sentence_text.lower() not in seen_facts:
            seen_facts.add(sentence_text.lower())
            facts.append(sentence_text)
            if len(facts) >= 10:
                break

    hash_basis = re.sub(r"\s+", " ", extracted_text).strip().lower()
    content_hash = hashlib.sha256(hash_basis.encode("utf-8")).hexdigest()

    return ExtractedPageContent(
        page_title=title_text[:500],
        meta_description=meta_description,
        headings=headings,
        extracted_text=extracted_text,
        extracted_facts=facts,
        content_hash=content_hash,
        discovered_links=discovered_links,
    )
