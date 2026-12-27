from collections import Counter
from dataclasses import dataclass, field
import hashlib
import re
from typing import List, Sequence

_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")

_STOP_WORDS = {
    "the",
    "and",
    "for",
    "that",
    "with",
    "this",
    "from",
    "are",
    "was",
    "were",
    "have",
    "has",
    "had",
    "not",
    "but",
    "you",
    "your",
    "our",
    "can",
    "will",
    "into",
    "about",
    "more",
    "all",
    "its",
    "their",
    "they",
    "them",
}

_SLOP_AND_SPAM_PHRASES = (
    "in today's fast-paced digital landscape",
    "delve into the ever-evolving",
    "as an ai language model",
    "in conclusion, it is important to note",
    "buy cheap online",
    "click here to claim your prize",
    "casino bonus free spins",
    "guaranteed instant payday",
)


@dataclass(frozen=True)
class QualityAssessment:
    """Content quality and spam/thin-page signal for an extracted web page."""

    score: float
    is_thin: bool
    is_spam: bool
    reasons: List[str] = field(default_factory=list)


def compute_simhash(text: str) -> str:
    """
    Compute a 64-bit SimHash fingerprint (16-char lowercase hex) from 3-word
    shingles for fast near-duplicate detection.
    """
    tokens = _TOKEN_RE.findall((text or "").lower())
    if not tokens:
        return "0" * 16

    if len(tokens) >= 3:
        features = [
            f"{tokens[i]} {tokens[i + 1]} {tokens[i + 2]}"
            for i in range(len(tokens) - 2)
        ]
    else:
        features = tokens

    weights = Counter(features)
    vector = [0] * 64
    for feature, weight in weights.items():
        digest = hashlib.sha256(feature.encode("utf-8")).digest()
        value = int.from_bytes(digest[:8], "big")
        for bit in range(64):
            if (value >> bit) & 1:
                vector[bit] += weight
            else:
                vector[bit] -= weight

    fingerprint = 0
    for bit, total in enumerate(vector):
        if total > 0:
            fingerprint |= 1 << bit
    return f"{fingerprint:016x}"


def hamming_distance(simhash_a: str, simhash_b: str) -> int:
    """Compute bitwise Hamming distance between two 64-bit hex SimHash values."""
    if not simhash_a or not simhash_b:
        return 64
    return (int(simhash_a, 16) ^ int(simhash_b, 16)).bit_count()


def score_content_quality(
    text: str,
    markdown: str = "",
    title: str = "",
    links: Sequence[str] = (),
) -> QualityAssessment:
    """
    Evaluate content quality on a [0.0, 1.0] scale, flagging thin content,
    keyword stuffing, link farms, and obvious AI-slop / spam templates.
    """
    body = (text or markdown or "").strip()
    tokens = _TOKEN_RE.findall(body.lower())
    word_count = len(tokens)
    score = 1.0
    reasons: List[str] = []
    is_thin = False
    is_spam = False

    if word_count < 25:
        is_thin = True
        score -= 0.80
        reasons.append("thin_content")
    elif word_count < 60:
        score -= 0.25
        reasons.append("short_content")

    if word_count >= 25:
        unique_ratio = len(set(tokens)) / word_count
        if unique_ratio < 0.22:
            is_spam = True
            score -= 0.55
            reasons.append("low_lexical_diversity")
        elif unique_ratio < 0.35:
            score -= 0.15
            reasons.append("repetitive_text")

        content_tokens = [tok for tok in tokens if tok not in _STOP_WORDS]
        if content_tokens:
            _, top_freq = Counter(content_tokens).most_common(1)[0]
            top_ratio = top_freq / len(content_tokens)
            if top_ratio > 0.22 and len(content_tokens) >= 20:
                is_spam = True
                score -= 0.45
                reasons.append("keyword_stuffing")

    link_count = len(links)
    if link_count >= 20 and word_count > 0 and (word_count / link_count) < 4.0:
        is_spam = True
        score -= 0.5
        reasons.append("high_link_density")

    lowered = f"{title} {body}".lower()
    slop_hits = sum(1 for phrase in _SLOP_AND_SPAM_PHRASES if phrase in lowered)
    if slop_hits >= 2:
        is_spam = True
        score -= 0.6
        reasons.append("spam_or_slop_phrases")
    elif slop_hits == 1:
        score -= 0.25
        reasons.append("possible_slop_phrase")

    bounded = round(max(0.0, min(1.0, score)), 3)
    return QualityAssessment(
        score=bounded,
        is_thin=is_thin,
        is_spam=is_spam,
        reasons=reasons,
    )
