from dataclasses import dataclass
import json
import re
from typing import Any, List, Optional
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag

_BOILERPLATE_TAGS = {
    "script",
    "style",
    "noscript",
    "template",
    "svg",
    "iframe",
    "canvas",
    "nav",
    "footer",
    "aside",
    "form",
    "button",
    "input",
    "select",
    "textarea",
}

_BOILERPLATE_ROLES = {
    "navigation",
    "banner",
    "contentinfo",
    "complementary",
    "search",
    "dialog",
}

_BOILERPLATE_CLASS_RE = re.compile(
    r"(^|[-_])(cookie|consent|banner|sidebar|breadcrumb|share|social|newsletter|popup|modal|advert|ad-slot)([-_]|$)",
    re.IGNORECASE,
)

_CODE_LANG_RE = re.compile(r"(?:language-|lang-)([a-z0-9_+#.-]+)", re.IGNORECASE)
_WS_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")


@dataclass(frozen=True)
class ExtractedContent:
    """Boilerplate-stripped Markdown, clean plain text, and structured metadata."""

    title: str
    markdown: str
    text: str
    language: str
    canonical_url: str
    domain: str
    author: Optional[str] = None
    published_at: Optional[str] = None
    modified_at: Optional[str] = None


def _clean_inline_ws(value: str) -> str:
    return _WS_RE.sub(" ", value)


def _extract_domain(url: str) -> str:
    netloc = urlsplit(url).netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    return netloc


def _meta_content(soup: BeautifulSoup, *selectors: tuple[str, str]) -> Optional[str]:
    for attr, value in selectors:
        tag = soup.find("meta", attrs={attr: value})
        if tag and tag.get("content"):
            cleaned = str(tag["content"]).strip()
            if cleaned:
                return cleaned
    return None


def _parse_json_ld(soup: BeautifulSoup) -> List[dict[str, Any]]:
    records: List[dict[str, Any]] = []
    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        raw = script.string or script.get_text()
        if not raw or not raw.strip():
            continue
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if isinstance(data, dict):
            if isinstance(data.get("@graph"), list):
                records.extend(item for item in data["@graph"] if isinstance(item, dict))
            records.append(data)
        elif isinstance(data, list):
            records.extend(item for item in data if isinstance(item, dict))
    return records


def _extract_author_from_json_ld(records: List[dict[str, Any]]) -> Optional[str]:
    for record in records:
        author = record.get("author")
        if isinstance(author, str) and author.strip():
            return author.strip()
        if isinstance(author, dict) and author.get("name"):
            return str(author["name"]).strip()
        if isinstance(author, list):
            names = []
            for item in author:
                if isinstance(item, str) and item.strip():
                    names.append(item.strip())
                elif isinstance(item, dict) and item.get("name"):
                    names.append(str(item["name"]).strip())
            if names:
                return ", ".join(names)
    return None


def _extract_date_from_json_ld(
    records: List[dict[str, Any]], key: str
) -> Optional[str]:
    for record in records:
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _extract_metadata(soup: BeautifulSoup, url: str) -> dict[str, Optional[str]]:
    json_ld = _parse_json_ld(soup)

    title = None
    if soup.title and soup.title.string and soup.title.string.strip():
        title = _clean_inline_ws(soup.title.string).strip()
    if not title:
        title = _meta_content(soup, ("property", "og:title"), ("name", "twitter:title"))
    if not title:
        h1 = soup.find("h1")
        if h1:
            title = _clean_inline_ws(h1.get_text(" ", strip=True)).strip()
    title = (title or url)[:500]

    language = "und"
    html_tag = soup.find("html")
    if html_tag and html_tag.get("lang"):
        language = str(html_tag["lang"]).split("-")[0].strip().lower() or "und"
    else:
        meta_lang = _meta_content(soup, ("http-equiv", "content-language"))
        if meta_lang:
            language = meta_lang.split(",")[0].split("-")[0].strip().lower() or "und"

    canonical_url = url
    canonical_link = soup.find("link", rel=lambda r: r and "canonical" in r)
    if canonical_link and canonical_link.get("href"):
        canonical_url = urljoin(url, str(canonical_link["href"]).strip())
    else:
        og_url = _meta_content(soup, ("property", "og:url"))
        if og_url:
            canonical_url = urljoin(url, og_url)

    author = (
        _meta_content(
            soup,
            ("name", "author"),
            ("property", "article:author"),
            ("name", "dc.creator"),
        )
        or _extract_author_from_json_ld(json_ld)
    )

    published_at = (
        _meta_content(
            soup,
            ("property", "article:published_time"),
            ("name", "publish-date"),
            ("name", "pubdate"),
            ("name", "date"),
            ("itemprop", "datePublished"),
        )
        or _extract_date_from_json_ld(json_ld, "datePublished")
    )
    if not published_at:
        time_tag = soup.find("time", attrs={"datetime": True})
        if time_tag and time_tag.get("datetime"):
            published_at = str(time_tag["datetime"]).strip() or None

    modified_at = (
        _meta_content(
            soup,
            ("property", "article:modified_time"),
            ("property", "og:updated_time"),
            ("itemprop", "dateModified"),
        )
        or _extract_date_from_json_ld(json_ld, "dateModified")
    )

    return {
        "title": title,
        "language": language,
        "canonical_url": canonical_url,
        "domain": _extract_domain(canonical_url or url),
        "author": author,
        "published_at": published_at,
        "modified_at": modified_at,
    }


def _strip_boilerplate(soup: BeautifulSoup) -> None:
    for tag in soup.find_all(list(_BOILERPLATE_TAGS)):
        tag.decompose()

    protected = {"html", "body", "main", "article"}
    for tag in list(soup.find_all(True)):
        if not isinstance(tag, Tag) or tag.attrs is None:
            continue
        if tag.name in protected:
            continue
        role = str(tag.get("role") or "").lower()
        if role in _BOILERPLATE_ROLES:
            tag.decompose()
            continue
        if tag.get("aria-hidden") == "true" or tag.has_attr("hidden"):
            tag.decompose()
            continue
        classes = " ".join(tag.get("class") or [])
        elem_id = str(tag.get("id") or "")
        if (classes and _BOILERPLATE_CLASS_RE.search(classes)) or (
            elem_id and _BOILERPLATE_CLASS_RE.search(elem_id)
        ):
            tag.decompose()


def _select_main_root(soup: BeautifulSoup) -> Tag:
    for selector in (
        lambda s: s.find("article"),
        lambda s: s.find("main"),
        lambda s: s.find(attrs={"role": "main"}),
    ):
        candidate = selector(soup)
        if candidate is not None and len(candidate.get_text(" ", strip=True)) >= 40:
            return candidate
    return soup.body or soup


def _detect_code_language(node: Tag) -> str:
    for target in (node, node.find("code")):
        if not isinstance(target, Tag):
            continue
        classes = " ".join(target.get("class") or [])
        match = _CODE_LANG_RE.search(classes)
        if match:
            return match.group(1).lower()
    return ""


def _render_inline(node: Tag | NavigableString, base_url: str) -> str:
    if isinstance(node, NavigableString):
        return _clean_inline_ws(str(node))
    if not isinstance(node, Tag):
        return ""
    name = node.name.lower()
    if name == "br":
        return "\n"
    if name == "code":
        code_text = node.get_text()
        if not code_text.strip():
            return ""
        return f"`{code_text.strip()}`"
    inner = "".join(_render_inline(child, base_url) for child in node.children)
    if name in {"strong", "b"}:
        stripped = inner.strip()
        return f"**{stripped}**" if stripped else ""
    if name in {"em", "i"}:
        stripped = inner.strip()
        return f"*{stripped}*" if stripped else ""
    if name == "a":
        label = _clean_inline_ws(inner).strip()
        href = str(node.get("href") or "").strip()
        if not label:
            return ""
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            return label
        resolved = urljoin(base_url, href)
        return f"[{label}]({resolved})"
    return inner


def _render_table(table: Tag, base_url: str) -> str:
    rows: List[List[str]] = []
    for tr in table.find_all("tr"):
        cells = tr.find_all(["th", "td"])
        if not cells:
            continue
        rendered_cells = []
        for cell in cells:
            text = _clean_inline_ws(
                "".join(_render_inline(c, base_url) for c in cell.children)
            ).strip()
            rendered_cells.append(text.replace("|", "\\|"))
        rows.append(rendered_cells)

    if not rows:
        return ""
    col_count = max(len(r) for r in rows)
    normalized = [r + [""] * (col_count - len(r)) for r in rows]
    header = normalized[0]
    separator = ["---"] * col_count
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(separator) + " |",
    ]
    for row in normalized[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _render_list(list_tag: Tag, base_url: str, indent: int = 0) -> str:
    ordered = list_tag.name.lower() == "ol"
    lines: List[str] = []
    index = 1
    for li in list_tag.find_all("li", recursive=False):
        prefix = f"{'  ' * indent}{index}. " if ordered else f"{'  ' * indent}- "
        inline_parts: List[str] = []
        nested_blocks: List[str] = []
        for child in li.children:
            if isinstance(child, Tag) and child.name.lower() in {"ul", "ol"}:
                nested = _render_list(child, base_url, indent + 1)
                if nested:
                    nested_blocks.append(nested)
            else:
                inline_parts.append(_render_inline(child, base_url))
        item_text = _clean_inline_ws("".join(inline_parts)).strip()
        if item_text:
            lines.append(f"{prefix}{item_text}")
            index += 1
        lines.extend(nested_blocks)
    return "\n".join(lines)


def _render_blocks(node: Tag, base_url: str) -> List[str]:
    blocks: List[str] = []
    inline_buffer: List[str] = []

    def _flush_inline() -> None:
        if not inline_buffer:
            return
        text = _clean_inline_ws("".join(inline_buffer)).strip()
        inline_buffer.clear()
        if text:
            blocks.append(text)

    for child in node.children:
        if isinstance(child, NavigableString):
            if str(child).strip():
                inline_buffer.append(str(child))
            continue
        if not isinstance(child, Tag):
            continue

        name = child.name.lower()
        if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            _flush_inline()
            level = int(name[1])
            heading_text = _clean_inline_ws(
                "".join(_render_inline(c, base_url) for c in child.children)
            ).strip()
            if heading_text:
                blocks.append(f"{'#' * level} {heading_text}")
        elif name == "pre":
            _flush_inline()
            lang = _detect_code_language(child)
            code_text = child.get_text().strip("\n")
            if code_text:
                blocks.append(f"```{lang}\n{code_text}\n```")
        elif name == "table":
            _flush_inline()
            rendered = _render_table(child, base_url)
            if rendered:
                blocks.append(rendered)
        elif name in {"ul", "ol"}:
            _flush_inline()
            rendered = _render_list(child, base_url)
            if rendered:
                blocks.append(rendered)
        elif name == "blockquote":
            _flush_inline()
            sub_blocks = _render_blocks(child, base_url)
            if sub_blocks:
                quoted = "\n".join(
                    f"> {line}" if line else ">"
                    for line in "\n\n".join(sub_blocks).splitlines()
                )
                blocks.append(quoted)
        elif name == "hr":
            _flush_inline()
            blocks.append("---")
        elif name == "p":
            _flush_inline()
            para = _clean_inline_ws(
                "".join(_render_inline(c, base_url) for c in child.children)
            ).strip()
            if para:
                blocks.append(para)
        elif name in {
            "div",
            "section",
            "article",
            "main",
            "header",
            "figure",
            "figcaption",
            "details",
            "summary",
            "dl",
            "dt",
            "dd",
        }:
            _flush_inline()
            blocks.extend(_render_blocks(child, base_url))
        else:
            inline_buffer.append(_render_inline(child, base_url))

    _flush_inline()
    return blocks


def extract_content(html: str, url: str) -> ExtractedContent:
    """
    Strip boilerplate from HTML and return clean Markdown, plain text, and metadata.
    """
    soup = BeautifulSoup(html or "", "html.parser")
    meta = _extract_metadata(soup, url)

    _strip_boilerplate(soup)
    main_root = _select_main_root(soup)
    base_url = meta["canonical_url"] or url

    blocks = _render_blocks(main_root, base_url)
    markdown = _MULTI_NL_RE.sub("\n\n", "\n\n".join(blocks)).strip()
    plain_text = _clean_inline_ws(main_root.get_text(separator=" ", strip=True)).strip()

    return ExtractedContent(
        title=meta["title"] or url,
        markdown=markdown,
        text=plain_text,
        language=meta["language"] or "und",
        canonical_url=base_url,
        domain=meta["domain"] or _extract_domain(url),
        author=meta["author"],
        published_at=meta["published_at"],
        modified_at=meta["modified_at"],
    )
