"""HTML parsing, boilerplate/XBRL removal, table serialization, fact extraction, and link discovery."""

from dataclasses import dataclass, field
import hashlib
import re
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup, Comment, NavigableString, Tag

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

_NOISE_TAGS = frozenset(
    {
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
    }
)

_BLOCK_BOUNDARY_TAGS = frozenset(
    {
        "p",
        "div",
        "section",
        "article",
        "table",
        "ul",
        "ol",
        "li",
        "blockquote",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
    }
)

_HIDDEN_XBRL_TAGS = frozenset(
    {
        "ix:header",
        "ix:hidden",
        "ix:resources",
        "ix:references",
        "ix:relationship",
        "ix:footnote",
        "ix:exclude",
    }
)

_HIDDEN_XBRL_PREFIXES = ("xbrli:", "xbrldi:", "link:", "xl:")

_HIDDEN_STYLE_RE = re.compile(
    r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b",
    re.IGNORECASE,
)

_XBRL_QNAME_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9._-]{1,24}):([A-Za-z][A-Za-z0-9._-]{2,})\b")
_NON_XBRL_SCHEMES = frozenset({"http", "https", "ftp", "mailto", "tel"})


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


def _extract_heading_text(heading_tag: Tag) -> str:
    """Extract heading text while guarding against unclosed headings wrapping block elements."""
    parts: list[str] = []
    for child in heading_tag.children:
        if isinstance(child, NavigableString):
            parts.append(str(child))
        elif isinstance(child, Tag):
            child_name = (child.name or "").lower()
            if child_name in _BLOCK_BOUNDARY_TAGS:
                break
            parts.append(child.get_text(" ", strip=True))
    return _clean_whitespace(" ".join(parts))


def _is_raw_xbrl_line(text: str) -> bool:
    """Return True if a line is predominantly raw XBRL QNames / taxonomy identifiers."""
    matches = [
        m
        for m in _XBRL_QNAME_RE.finditer(text)
        if m.group(1).lower() not in _NON_XBRL_SCHEMES
    ]
    if not matches:
        return False

    # Strip matched taxonomy QNames and check whether meaningful natural-language prose remains.
    remainder = text
    for match in reversed(matches):
        remainder = remainder[: match.start()] + " " + remainder[match.end() :]
    alpha_words = re.findall(r"[A-Za-z]{2,}", remainder)
    return len(alpha_words) < 3


def _strip_hidden_and_noise_nodes(soup: BeautifulSoup) -> None:
    """Remove boilerplate, hidden CSS/ARIA elements, and hidden Inline XBRL metadata."""
    for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
        comment.extract()

    for node in list(soup.find_all(True)):
        if getattr(node, "attrs", None) is None:
            continue

        tag_name = (node.name or "").lower()
        if (
            tag_name in _NOISE_TAGS
            or tag_name in _HIDDEN_XBRL_TAGS
            or tag_name.startswith(_HIDDEN_XBRL_PREFIXES)
        ):
            node.decompose()
            continue

        if str(node.get("aria-hidden", "")).lower() == "true" or node.has_attr("hidden"):
            node.decompose()
            continue

        if str(node.get("role", "")).lower() == "navigation":
            node.decompose()
            continue

        style_val = str(node.get("style") or "")
        if style_val and _HIDDEN_STYLE_RE.search(style_val):
            node.decompose()


def _direct_table_rows(table: Tag) -> list[Tag]:
    """Return <tr> elements owned directly by `table`, excluding nested tables."""
    rows: list[Tag] = []
    for tr in table.find_all("tr"):
        parent_table = tr.find_parent("table")
        if parent_table is table:
            rows.append(tr)
    return rows


def _row_cells(tr: Tag) -> list[tuple[str, bool]]:
    """Extract cleaned (text, is_header_cell) tuples for direct cells of a table row."""
    cells: list[tuple[str, bool]] = []
    for cell in tr.find_all(["th", "td"], recursive=False):
        text = _clean_whitespace(cell.get_text(" ", strip=True))
        is_th = (cell.name or "").lower() == "th"
        colspan_raw = cell.get("colspan")
        repeat = 1
        if colspan_raw is not None:
            try:
                parsed_span = int(str(colspan_raw).strip())
                if 1 < parsed_span <= 8:
                    repeat = parsed_span
            except ValueError:
                repeat = 1
        cells.append((text, is_th))
        for _ in range(repeat - 1):
            cells.append((text if is_th else "", is_th))
    return cells


def _is_meaningful_cell(value: str) -> bool:
    if not value:
        return False
    if value in {"-", "--", "—", "–", "N/A", "n/a", "*", "(", ")", "%", "$"}:
        return False
    return bool(re.search(r"[A-Za-z0-9]", value))


def _looks_like_header_row(row: list[tuple[str, bool]]) -> bool:
    non_empty = [txt for txt, _ in row if _is_meaningful_cell(txt)]
    if len(non_empty) < 2:
        return False
    if all(is_th for txt, is_th in row if _is_meaningful_cell(txt)):
        return True
    # Styled <td> header rows typically contain short, non-sentence column titles
    return all(len(txt) <= 65 and not txt.endswith(".") for txt in non_empty)


def _format_tables_in_soup(soup: BeautifulSoup, content_root: Tag) -> None:
    """Serialize structured HTML tables into header-paired text lines in-place."""
    for table in reversed(list(content_root.find_all("table"))):
        if getattr(table, "attrs", None) is None:
            continue

        direct_rows = _direct_table_rows(table)
        parsed_rows: list[tuple[Tag, list[tuple[str, bool]]]] = []
        for tr in direct_rows:
            cells = _row_cells(tr)
            if any(_is_meaningful_cell(txt) for txt, _ in cells):
                parsed_rows.append((tr, cells))

        if len(parsed_rows) < 2:
            continue

        # Support 2-column key-value tables where each row uses <th>Key</th><td>Value</td>
        if all(
            len([c for c in cells if _is_meaningful_cell(c[0])]) == 2
            and cells[0][1]
            and not cells[1][1]
            for _, cells in parsed_rows
        ):
            kv_lines = [
                f"{cells[0][0]}: {cells[1][0]}"
                for _, cells in parsed_rows
                if _is_meaningful_cell(cells[0][0]) and _is_meaningful_cell(cells[1][0])
            ]
            if kv_lines:
                replacement = soup.new_tag("div")
                for line in kv_lines:
                    p_tag = soup.new_tag("p")
                    p_tag.string = line
                    replacement.append(p_tag)
                table.replace_with(replacement)
            continue

        thead_rows = [
            cells
            for tr, cells in parsed_rows
            if tr.find_parent("thead") is not None and tr.find_parent("table") is table
        ]

        header_row: list[tuple[str, bool]] | None = None
        body_start_idx = 0
        if thead_rows:
            header_row = thead_rows[-1]
            body_start_idx = sum(
                1 for tr, _ in parsed_rows if tr.find_parent("thead") is not None
            )
        elif _looks_like_header_row(parsed_rows[0][1]):
            header_row = parsed_rows[0][1]
            body_start_idx = 1

        if header_row is None or body_start_idx >= len(parsed_rows):
            continue

        headers = [txt for txt, _ in header_row]
        meaningful_headers = [h for h in headers if _is_meaningful_cell(h)]
        if len(meaningful_headers) < 2:
            continue

        formatted_lines: list[str] = []
        caption = table.find("caption")
        if caption and caption.find_parent("table") is table:
            caption_text = _clean_whitespace(caption.get_text(" ", strip=True))
            if caption_text and not _is_raw_xbrl_line(caption_text):
                formatted_lines.append(caption_text)

        for _, row_cells in parsed_rows[body_start_idx:]:
            if row_cells == header_row:
                continue

            parts: list[str] = []
            for idx, (val, _) in enumerate(row_cells):
                if not _is_meaningful_cell(val):
                    continue
                if _is_raw_xbrl_line(val):
                    continue
                col_header = headers[idx] if idx < len(headers) else ""
                if _is_meaningful_cell(col_header) and col_header.lower() != val.lower():
                    parts.append(f"{col_header}: {val}")
                else:
                    parts.append(val)

            if len(parts) >= 2:
                formatted_lines.append(" | ".join(parts))

        if formatted_lines:
            replacement = soup.new_tag("div")
            for line in formatted_lines:
                p_tag = soup.new_tag("p")
                p_tag.string = line
                replacement.append(p_tag)
            table.replace_with(replacement)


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
    """Extract clean metadata, headings, table-aware text, grounded facts, and links."""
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

    # Strip boilerplate, CSS-hidden nodes, and Inline XBRL hidden header/taxonomy blocks
    _strip_hidden_and_noise_nodes(soup)

    content_root = soup.find("main") or soup.find("article")
    if content_root is None or len(_clean_whitespace(content_root.get_text(" ", strip=True))) < 80:
        content_root = soup.body or soup

    # Convert structured tables into readable Header: Value lines while preserving surrounding context
    _format_tables_in_soup(soup, content_root)

    # Extract deduplicated headings
    headings: list[str] = []
    seen_headings: set[str] = set()
    for heading_tag in content_root.find_all(["h1", "h2", "h3"]):
        text = _extract_heading_text(heading_tag)
        if 2 <= len(text) <= 200 and not _is_raw_xbrl_line(text):
            key = text.lower()
            if key not in seen_headings:
                seen_headings.add(key)
                headings.append(text)
            if len(headings) >= 25:
                break

    if not title_text and headings:
        title_text = headings[0]

    # Extract meaningful text blocks, filtering XBRL identifier lines & duplicates
    raw_text = content_root.get_text(separator="\n")
    lines: list[str] = []
    seen_lines: set[str] = set()
    for raw_line in raw_text.splitlines():
        cleaned = _clean_whitespace(raw_line)
        if len(cleaned) < 2:
            continue
        if re.fullmatch(r"[\W_]+", cleaned):
            continue
        if _is_raw_xbrl_line(cleaned):
            continue
        if cleaned.lower() in seen_lines:
            continue
        seen_lines.add(cleaned.lower())
        lines.append(cleaned)

    extracted_text = "\n".join(lines)[:max_extracted_chars].strip()

    # Extract strictly verbatim factual snippets from paragraphs/list items/table rows & meta description
    facts: list[str] = []
    seen_facts: set[str] = set()
    if meta_description and not _is_raw_xbrl_line(meta_description):
        facts.append(meta_description)
        seen_facts.add(meta_description.lower())

    for block in content_root.find_all(["p", "li"]):
        sentence_text = _clean_whitespace(block.get_text(" ", strip=True))
        if _is_raw_xbrl_line(sentence_text):
            continue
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
