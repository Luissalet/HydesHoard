"""Word-level dictation checks. Only the owner sees excerpts and selects vocabulary."""
import re
from unicodedata import combining, normalize

from .errors import DomainError

WORDS = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
PREFERENCES = "/api/dictation/preferences"


def words(text):
    return WORDS.findall(normalize("NFC", text))


def compare(reference, hypothesis):
    """Minimum word edits. Keep accents and ignore punctuation and case."""
    expected, heard = words(reference), words(hypothesis)
    if not expected:
        raise DomainError("studio_no_reference", 422)
    a, b = [v.casefold() for v in expected], [v.casefold() for v in heard]
    # Among equally short alignments prefer matching accent variants to each other.
    # The secondary penalty for all substitutions together stays below one word edit.
    unit = len(a) + len(b) + 1
    folded = {w: "".join(c for c in normalize("NFD", w) if not combining(c)) for w in set(a+b)}

    def substitution(x, y):
        return 0 if x == y else unit + (folded[x] != folded[y])

    cost = [[n*unit for n in range(len(b)+1)]]
    for i, word in enumerate(a, 1):
        row = [i*unit]
        prior = cost[-1]
        for j, other in enumerate(b, 1):
            row.append(min(prior[j-1]+substitution(word, other), prior[j]+unit, row[-1]+unit))
        cost.append(row)
    i, j = len(a), len(b)
    changes = []
    while i or j:
        if i and j and a[i-1] == b[j-1]:
            i, j = i-1, j-1
        elif i and j and cost[i][j] == cost[i-1][j-1] + substitution(a[i-1], b[j-1]):
            changes.append({"heard": heard[j-1], "expected": expected[i-1]})
            i, j = i-1, j-1
        elif i and cost[i][j] == cost[i-1][j] + unit:
            changes.append({"heard": "", "expected": expected[i-1]})
            i -= 1
        else:
            changes.append({"heard": heard[j-1], "expected": ""})
            j -= 1
    return {"words": len(a), "errors": len(changes), "wer": round(100*len(changes)/len(a), 1),
            "changes": changes[::-1]}


def summary(rows):
    results = {}
    for lang in ("es", "en"):
        tests = [r["dictation"] for r in rows if r["lang"] == lang and r.get("dictation")]
        count = sum(t["original"]["words"] for t in tests)
        errors = sum(t["original"]["errors"] for t in tests)
        paired = [t for t in tests if t.get("repeat")]
        paired_words = sum(t["original"]["words"] for t in paired)
        results[lang] = {
            "reviewed": len(tests), "words": count, "errors": errors,
            "wer": round(100*errors/count, 1) if count else None,
            "paired": len(paired),
            "before": round(100*sum(t["original"]["errors"] for t in paired)/paired_words, 1) if paired else None,
            "after": round(100*sum(t["repeat"]["errors"] for t in paired)/paired_words, 1) if paired else None,
        }
    return results


def preferences(voice, update=None):
    if update is None:
        response = voice._request("GET", PREFERENCES)
    else:
        response = voice._request("PUT", PREFERENCES, json=update)
    try:
        values = response.json()
        terms = values["vocabulary"]
        if response.is_success and isinstance(terms, list) and all(isinstance(t, str) for t in terms):
            return values
    except (ValueError, KeyError, TypeError):
        pass
    raise DomainError("studio_vocabulary", 503)


def add_terms(voice, review, terms):
    choices = {c["expected"] for c in review["original"]["changes"] if c["expected"]}
    if not terms or not set(terms) <= choices:
        raise DomainError("studio_no_reference", 422)
    prefs = preferences(voice)
    existing = prefs["vocabulary"]
    additions = [v for v in dict.fromkeys(terms) if v not in existing]
    if not additions:
        return
    if len(existing) + len(additions) > 128:
        raise DomainError("studio_vocabulary_full", 409)
    if prefs != preferences(voice):
        raise DomainError("studio_vocabulary", 409)
    saved = preferences(voice, {**prefs, "vocabulary": existing + additions})
    if not set(terms) <= set(saved["vocabulary"]):
        raise DomainError("studio_vocabulary", 503)


def hint(voice):
    # Fit whole terms within the compatibility endpoint's prompt limit, newest first.
    terms = []
    for value in reversed(preferences(voice)["vocabulary"]):
        if len(", ".join([*terms, value])) <= 1000:
            terms.append(value)
    return ", ".join(terms)
