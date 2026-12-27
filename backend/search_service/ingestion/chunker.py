from dataclasses import asdict, dataclass
import re
from typing import Any, Dict, List, Tuple

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_FENCE_RE = re.compile(r"^\s*```")
_WORD_RE = re.compile(r"\S+")


@dataclass(frozen=True)
class DocumentChunk:
    """Heading-aware passage chunk with exact character offsets for citations."""

    chunk_index: int
    heading: str
    heading_path: str
    text: str
    char_start: int
    char_end: int
    token_count: int

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def estimate_tokens(text: str) -> int:
    """Fast deterministic token approximation (~1.3 tokens per whitespace word)."""
    words = len(_WORD_RE.findall(text or ""))
    if words == 0:
        return 0
    return max(1, int(round(words * 1.3)))


def _split_large_section(
    section_text: str,
    section_start: int,
    target_tokens: int,
    max_tokens: int,
) -> List[Tuple[int, int, str]]:
    """Split an oversized Markdown section on paragraph/line boundaries."""
    if estimate_tokens(section_text) <= max_tokens:
        stripped = section_text.strip()
        if not stripped:
            return []
        lead = section_text.find(stripped)
        start = section_start + max(0, lead)
        return [(start, start + len(stripped), stripped)]

    pieces: List[Tuple[int, int, str]] = []
    # Split by blank lines while preserving exact offsets in section_text.
    raw_paras: List[Tuple[int, int, str]] = []
    pos = 0
    for match in re.finditer(r"\n\s*\n", section_text):
        seg = section_text[pos : match.start()]
        if seg.strip():
            lead = seg.find(seg.strip())
            s = pos + lead
            raw_paras.append((s, s + len(seg.strip()), seg.strip()))
        pos = match.end()
    tail = section_text[pos:]
    if tail.strip():
        lead = tail.find(tail.strip())
        s = pos + lead
        raw_paras.append((s, s + len(tail.strip()), tail.strip()))

    # Further break any single gigantic paragraph by sentence or word window.
    normalized_units: List[Tuple[int, int, str]] = []
    for p_start, p_end, p_text in raw_paras:
        if estimate_tokens(p_text) <= max_tokens:
            normalized_units.append((p_start, p_end, p_text))
            continue
        cursor = 0
        words = list(_WORD_RE.finditer(p_text))
        approx_words_per_chunk = max(20, int(target_tokens / 1.3))
        while cursor < len(words):
            end_idx = min(len(words), cursor + approx_words_per_chunk)
            u_start = p_start + words[cursor].start()
            u_end = p_start + words[end_idx - 1].end()
            normalized_units.append(
                (u_start, u_end, section_text[u_start:u_end].strip())
            )
            cursor = end_idx

    current_start: int | None = None
    current_end: int = 0
    current_tokens = 0

    for u_start, u_end, u_text in normalized_units:
        u_tokens = estimate_tokens(u_text)
        if current_start is None:
            current_start = u_start
            current_end = u_end
            current_tokens = u_tokens
            continue
        if current_tokens + u_tokens <= max_tokens and current_tokens < target_tokens:
            current_end = u_end
            current_tokens += u_tokens
        else:
            chunk_text = section_text[current_start:current_end].strip()
            if chunk_text:
                pieces.append(
                    (
                        section_start + current_start,
                        section_start + current_end,
                        chunk_text,
                    )
                )
            current_start = u_start
            current_end = u_end
            current_tokens = u_tokens

    if current_start is not None:
        chunk_text = section_text[current_start:current_end].strip()
        if chunk_text:
            pieces.append(
                (
                    section_start + current_start,
                    section_start + current_end,
                    chunk_text,
                )
            )

    return pieces


def chunk_markdown(
    markdown: str,
    target_tokens: int = 400,
    max_tokens: int = 550,
) -> List[DocumentChunk]:
    """
    Split Markdown into heading-aware passage chunks with exact character offsets.

    Respects fenced code blocks so `#` comments inside code are never treated as
    headings, and preserves the full heading breadcrumb (`heading_path`) on each
    resulting chunk for precise RAG citations.
    """
    if not markdown or not markdown.strip():
        return []

    lines = markdown.splitlines(keepends=True)
    sections: List[Tuple[str, str, int, int]] = []
    heading_stack: List[Tuple[int, str]] = []
    in_fence = False

    section_heading = ""
    section_path = ""
    section_start = 0
    offset = 0

    for line in lines:
        if _FENCE_RE.match(line):
            in_fence = not in_fence
            offset += len(line)
            continue

        if not in_fence:
            heading_match = _HEADING_RE.match(line.strip())
            if heading_match:
                if offset > section_start:
                    sections.append(
                        (section_heading, section_path, section_start, offset)
                    )
                level = len(heading_match.group(1))
                title = heading_match.group(2).strip()
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, title))
                section_heading = title
                section_path = " > ".join(item[1] for item in heading_stack)
                section_start = offset
        offset += len(line)

    if offset > section_start:
        sections.append((section_heading, section_path, section_start, offset))

    chunks: List[DocumentChunk] = []
    for heading, heading_path, s_start, s_end in sections:
        section_text = markdown[s_start:s_end]
        if not section_text.strip():
            continue
        for c_start, c_end, c_text in _split_large_section(
            section_text,
            s_start,
            target_tokens=target_tokens,
            max_tokens=max_tokens,
        ):
            chunks.append(
                DocumentChunk(
                    chunk_index=len(chunks),
                    heading=heading,
                    heading_path=heading_path,
                    text=c_text,
                    char_start=c_start,
                    char_end=c_end,
                    token_count=estimate_tokens(c_text),
                )
            )

    return chunks
