"""Deterministic, offline rubric judge.

Scores an answer against a gold reference on three rubrics, each 0-2:
  - groundedness: how much of the gold answer's content the answer covers
  - relevance:    how much of the question the answer addresses
  - accuracy:     token F1 with numeric and explicit contradiction checks

No model, no network, no API key. The judge is deliberately simple and
fully deterministic: the same input always produces the same score. It is
a lexical approximation for the synthetic English bookstore cases.
"""
from __future__ import annotations

import re

# Common words that carry no scoring signal.
STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "it", "its",
    "in", "on", "at", "to", "of", "for", "with", "and", "or", "you", "your",
    "we", "our", "can", "do", "does", "i", "me", "my", "by", "from", "as",
    "if", "so", "that", "this", "there", "here", "how",
    "what", "when", "where", "which", "who", "am", "have", "has",
    "get", "got", "per", "us", "up", "out", "about", "into", "over",
}

_TOKEN_RE = re.compile(r"\$?\d+(?:\.\d+)?%?|[a-z]+(?:['-][a-z]+)?")
_NUMBER = re.compile(r"\$?\d+(?:\.\d+)?%?")


def _normalize(text: str) -> str:
    text = text.lower().replace("’", "'")
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    text = re.sub(r"\$\s+", "$", text)
    text = re.sub(r"(?<=\d)\s*(?:percent\b|%)", "%", text)
    text = re.sub(r"\b(?:cannot|can't)\b", "can not", text)
    text = re.sub(r"n't\b", " not", text)
    text = re.sub(r"\b(?:out[ -]of[ -]stock|unavailable)\b", "not available", text)
    return re.sub(r"\bin[ -]stock\b", "available", text)


def _number(token: str) -> str:
    """Keep units and significant digits, so $6.00 matches $6 and 300 stays 300."""
    value = token.removesuffix("%")
    if "." in value:
        value = value.rstrip("0").rstrip(".")
    return value + ("%" if token.endswith("%") else "")


def _contradicts(gold: str, answer: str) -> bool:
    """Check explicit polarity cues without treating every 'not' as global."""
    def cues(text: str) -> dict[str, bool]:
        result = {}
        leading = re.match(r"\s*(yes|no)\b", text)
        if leading:
            result["reply"] = leading[1] == "yes"
        for match in re.finditer(r"\b(not\s+|never\s+)?available\b", text):
            result["availability"] = not match[1]
        for match in re.finditer(r"\b(can|do|does|is|are)\s+(not\s+)?([a-z]+)\b", text):
            result[match[1] + " " + match[3]] = not match[2]
        return result

    expected, observed = cues(gold), cues(answer)
    return any(expected[key] != observed[key] for key in expected.keys() & observed.keys())


def _stem(word: str) -> str:
    """Minimal stemmer: -ies -> -y, strip -ing/-ed (undoubling a doubled
    consonant), strip a trailing -s. Applied to both sides, so paraphrases
    such as cancel/cancelled and order/orders match."""
    if _NUMBER.fullmatch(word):
        return _number(word)
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    original = word
    if len(word) > 4 and word.endswith("ing"):
        word = word[:-3]
    elif len(word) > 3 and word.endswith("ed"):
        word = word[:-2]
    if word != original and len(word) > 1 and word[-1] == word[-2] and word[-1] not in "aeiou":
        word = word[:-1]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us")):
        word = word[:-1]
    return word


def _tokens(text: str) -> set[str]:
    raw = {t for t in _TOKEN_RE.findall(text.lower()) if t not in STOPWORDS}
    return {s for s in (_stem(t) for t in raw) if s and s not in STOPWORDS}


def _score_from_ratio(ratio: float, high: float = 0.5, low: float = 0.25) -> int:
    if ratio >= high:
        return 2
    if ratio >= low:
        return 1
    return 0


def judge(question: str, gold: str, answer: str) -> dict[str, int]:
    """Score one answer. Returns {"groundedness": 0-2, "relevance": 0-2, "accuracy": 0-2}."""
    gold, answer = _normalize(gold), _normalize(answer)
    question = _normalize(question)
    q_tokens = _tokens(question)
    gold_tokens = _tokens(gold)
    ans_tokens = _tokens(answer)

    if not ans_tokens:
        return {"groundedness": 0, "relevance": 0, "accuracy": 0}

    # Groundedness: share of gold content covered by the answer.
    groundedness = _score_from_ratio(
        len(gold_tokens & ans_tokens) / len(gold_tokens) if gold_tokens else 0.0
    )

    # Relevance: share of the question+gold vocabulary the answer covers.
    # (Measured against question ∪ gold, not the question alone: good short
    # answers such as "Yes, it is in stock" do not repeat the question's
    # nouns, so question-only overlap wrongly scores them 0.)
    topic = q_tokens | gold_tokens
    relevance = _score_from_ratio(
        len(topic & ans_tokens) / len(topic) if topic else 0.0
    )

    # Short reference answers can be complete without repeating question words.
    if gold_tokens and gold_tokens == ans_tokens:
        relevance = 2

    # Accuracy: F1 overlap between answer and gold content tokens.
    overlap = len(gold_tokens & ans_tokens)
    precision = overlap / len(ans_tokens)
    recall = overlap / len(gold_tokens) if gold_tokens else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if (precision + recall) > 0
        else 0.0
    )
    accuracy = 2 if f1 >= 0.6 else (1 if f1 >= 0.3 else 0)

    required = {t for t in gold_tokens if _NUMBER.fullmatch(t)}
    echo = _TOKEN_RE.findall(question) == _TOKEN_RE.findall(answer)
    if echo or not required.issubset(ans_tokens) or _contradicts(gold, answer):
        accuracy = 0

    return {"groundedness": groundedness, "relevance": relevance, "accuracy": accuracy}


def case_passes(scores: dict[str, int]) -> bool:
    """A case passes when it scores at least 4/6 with no rubric at 0."""
    return sum(scores.values()) >= 4 and min(scores.values()) >= 1
