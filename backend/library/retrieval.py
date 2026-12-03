"""Shared exact-token retrieval; normalization never changes source evidence."""
import html
import re

STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "to", "in", "on", "for",
    "is", "are", "was", "were", "do", "does", "did", "what", "how",
    "about", "this", "that", "it", "its", "with", "please",
    "customer", "customers", "review", "reviews", "say", "says",
}


def tokens(text: str) -> set[str]:
    normalized = html.unescape(text)
    normalized = re.sub(r"<br\s*/?>", " ", normalized, flags=re.IGNORECASE)
    normalized = normalized.casefold().replace("\u2019", "'").replace("\u2018", "'")
    normalized = re.sub(r"(?<=[a-z])'s\b", "", normalized)
    return set(re.findall(r"[a-z]+", normalized))


def keywords_for(question: str) -> list[str]:
    if not isinstance(question, str) or not question.strip() or len(question) > 500:
        raise ValueError("Question must contain 1 to 500 characters.")
    keywords = sorted(t for t in tokens(question) - STOPWORDS if len(t) > 1)
    if not keywords:
        raise ValueError("Please include a specific English search term.")
    return keywords


def rank_reviews(rows, keywords: list[str]) -> list[dict]:
    matches = []
    for row in rows:
        matched = sorted(set(keywords) & tokens(row["review_text"]))
        if matched:
            matches.append({**dict(row), "matched_terms": matched, "score": len(matched)})
    matches.sort(key=lambda item: (-item["score"], item["review_id"]))
    return matches
