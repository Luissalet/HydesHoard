"""Follow a script while it is said aloud, and measure what was said, changed or skipped.

A recogniser gives phrases, not words with their place in the text. Each phrase is aligned with the part of the script
around the point where the speaker was, so somebody can skip a paragraph, go back or say a sentence in other words.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache
import re
import unicodedata

_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)?")
_SMALL = 3
BEHIND, AHEAD = 160, 420
SKIP, EXTRA, CHANGE = 0.15, 0.5, 0.6
LONG_PAUSE_MS = 1500
FILLERS = frozenset("eh em ehm este bueno vale pues digamos basicamente um uh er erm like well okay ok actually basically".split())
SAID, CHANGED = 0.75, 0.35


def fold(word: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFD", word.casefold()) if not unicodedata.combining(char)).replace("’", "'")


def said_words(text: str) -> list[str]:
    return [fold(word) for word in _WORD.findall(text)]


@lru_cache(maxsize=65536)
def likeness(one: str, other: str) -> float:
    """1 for the same word, a part of it for one that a recogniser confuses, 0 for another one."""
    if one == other:
        return 1.0
    if min(len(one), len(other)) < 4 or abs(len(one) - len(other)) > 3:
        # A number can be written with figures and heard with letters.
        return 0.5 if one.isdigit() != other.isdigit() and max(len(one), len(other)) > 1 and (one.isdigit() or other.isdigit()) else 0.0
    ratio = SequenceMatcher(None, one, other, autojunk=False).ratio()
    return ratio if ratio >= 0.72 else 0.0


def align(heard: list[str], script: list[str], expected: int) -> list[tuple[int, int]]:
    """The best ``(heard, script)`` pairs, in order. Starting far from ``expected`` costs a little."""
    width = len(script)
    if not heard or not width:
        return []
    score = [-min(3.0, 0.02 * abs(column - expected)) for column in range(width + 1)]
    paths: list[bytearray] = []
    for word in heard:
        row, path = [score[0] - EXTRA], bytearray(width + 1)
        path[0] = 1
        for column in range(1, width + 1):
            alike = likeness(word, script[column - 1])
            gain = alike * (0.8 if len(word) <= _SMALL else 2.0) if alike else -CHANGE
            best, step = score[column - 1] + gain, 0
            if score[column] - EXTRA > best:
                best, step = score[column] - EXTRA, 1
            if row[column - 1] - SKIP > best:
                best, step = row[column - 1] - SKIP, 2
            row.append(best)
            path[column] = step
        score = row
        paths.append(path)
    column, line, pairs = max(range(width + 1), key=score.__getitem__), len(heard), []
    while line:
        step = paths[line - 1][column] if column else 1
        if step == 0:
            line, column = line - 1, column - 1
            if likeness(heard[line], script[column]):
                pairs.append((line, column))
        elif step == 1:
            line -= 1
        else:
            column -= 1
    pairs.reverse()
    return _together(pairs, heard, expected)


def _together(pairs: list[tuple[int, int]], heard: list[str], expected: int) -> list[tuple[int, int]]:
    """Without the words that were only found alone, far from the others and from where the speaker was."""
    groups: list[list[tuple[int, int]]] = []
    for pair in pairs:
        if groups and pair[1] - groups[-1][-1][1] <= 4:
            groups[-1].append(pair)
        else:
            groups.append([pair])
    def solid(group: list[tuple[int, int]]) -> bool:
        long = sum(len(heard[line]) > _SMALL for line, _ in group)
        return (long > 0 or len(group) > 2) if abs(group[0][1] - expected) <= 8 else long > 1

    return [pair for group in groups if solid(group) for pair in group]


class Follower:
    """One rehearsal of one script. ``blocks`` are the ones of the script, with their sentences."""

    def __init__(self, blocks: list[dict]):
        self.words: list[str] = []
        self.lines: list[dict] = []
        self.starts: list[int] = []
        self.sections: list[dict] = []
        section = None
        for block in blocks:
            if block["kind"] == "heading":
                section = {"block": block["id"], "title": block["text"], "line": len(self.lines), "expected_ms": 0}
                self.sections.append(section)
            if section is not None:
                section["expected_ms"] += block.get("ms", 0)
            if block["kind"] != "say":
                continue
            for index, sentence in enumerate(block["sentences"]):
                said = said_words(sentence)
                if said:
                    self.starts.append(len(self.words))
                    self.lines.append({"block": block["id"], "index": index, "words": len(said)})
                    self.words += said
        self.position = self.furthest = 0
        self.matched: dict[int, tuple[int, int]] = {}
        self.phrases: list[dict] = []
        self.passes = [0] * len(self.lines)

    def line_of(self, word: int) -> int:
        return bisect_right(self.starts, word) - 1

    def place(self) -> dict:
        """The sentence that comes now, and how many of its words have been said."""
        if self.position >= len(self.words):
            return {"done": True, "word": len(self.words), "line": len(self.lines) - 1, **({"block": self.lines[-1]["block"], "index": self.lines[-1]["index"]} if self.lines else {})}
        line = self.line_of(self.position)
        return {"done": False, "word": self.position, "line": line, "block": self.lines[line]["block"], "index": self.lines[line]["index"],
                "said": self.position - self.starts[line]}

    def move(self, block: str, index: int = 0) -> dict:
        """Somebody chose where to go on from."""
        for number, line in enumerate(self.lines):
            if line["block"] == block and line["index"] >= index:
                self.position = self.starts[number]
                break
        return self.place()

    def hear(self, text: str, start_ms: int, end_ms: int) -> dict:
        spoken = _WORD.findall(text)
        heard = [fold(word) for word in spoken]
        first = max(0, self.position - BEHIND)
        pairs = align(heard, self.words[first:self.position + AHEAD], self.position - first)
        number = len(self.phrases)
        self.phrases.append({"start_ms": start_ms, "end_ms": max(start_ms + 1, end_ms), "spoken": spoken, "pairs": [(line, column + first) for line, column in pairs]})
        touched = set()
        for line, column in self.phrases[-1]["pairs"]:
            self.matched[column] = (number, line)
            touched.add(self.line_of(column))
        for line in touched:
            begins = any(self.starts[line] <= column < self.starts[line] + 3 for _, column in self.phrases[-1]["pairs"])
            if begins or not self.passes[line]:
                self.passes[line] += 1
        if pairs:
            self.position = pairs[-1][1] + first + 1
            self.furthest = max(self.furthest, self.position)
        return self.place()

    def _when(self, phrase: dict, word: int) -> int:
        return round(phrase["start_ms"] + (phrase["end_ms"] - phrase["start_ms"]) * word / max(1, len(phrase["spoken"])))

    def report(self, seconds: float) -> dict:
        lines, last = [], self.line_of(self.furthest - 1) if self.furthest else -1
        for number, line in enumerate(self.lines):
            found = [(column, *self.matched[column]) for column in range(self.starts[number], self.starts[number] + line["words"]) if column in self.matched]
            share = len(found) / line["words"]
            state = "said" if share >= SAID else "changed" if share >= CHANGED else "unread" if number > last else "skipped"
            row = {"block": line["block"], "index": line["index"], "state": state, "times": self.passes[number]}
            if found and state != "skipped":
                _, phrase, word = found[0]
                row["at_ms"] = self._when(self.phrases[phrase], word)
                heard = self._heard(found, number)
                if state == "changed" or share < 0.95 or self._differs(heard, number):
                    row["heard"] = heard
            lines.append(row)
        states = Counter(row["state"] for row in lines)
        spoken_ms = sum(phrase["end_ms"] - phrase["start_ms"] for phrase in self.phrases)
        total = sum(len(phrase["spoken"]) for phrase in self.phrases)
        return {"wpm": round(total * 60_000 / spoken_ms) if spoken_ms and total >= 10 else None, "words": total,
                **{state: states.get(state, 0) for state in ("said", "changed", "skipped", "unread")},
                "repeated": sum(row["times"] > 1 for row in lines), "fillers": self._fillers(), "pauses": self._pauses(),
                "sections": self._section_times(lines, seconds), "sentences": lines, "added": self._added()}

    def _heard(self, found: list[tuple[int, int, int]], number: int) -> str:
        """The words between the first and the last that belong to the sentence, as they were said the last time."""
        phrase = found[-1][1]
        here = [word for _, at, word in found if at == phrase]
        first, last = min(here), max(here)
        spoken = self.phrases[phrase]
        owned = {line: column for line, column in spoken["pairs"]}
        begin, end = self.starts[number], self.starts[number] + self.lines[number]["words"]
        while first and first - 1 not in owned and first > min(here) - 6 and found[0][0] > begin:
            first -= 1
        while last + 1 < len(spoken["spoken"]) and last + 1 not in owned and last < max(here) + 6 and found[-1][0] + 1 < end:
            last += 1
        return " ".join(spoken["spoken"][first:last + 1])

    def _differs(self, heard: str, number: int) -> bool:
        """Whether a whole word was put in, apart from fillers and small ones."""
        own = self.words[self.starts[number]:self.starts[number] + self.lines[number]["words"]]
        return any(len(word) > _SMALL and word not in FILLERS and not any(likeness(word, other) for other in own) for word in said_words(heard))

    def _loose(self):
        """The words of each phrase that belong to no part of the script, in runs."""
        for phrase in self.phrases:
            owned, run = {line for line, _ in phrase["pairs"]}, []
            for word in range(len(phrase["spoken"]) + 1):
                if word < len(phrase["spoken"]) and word not in owned:
                    run.append(word)
                elif run:
                    yield phrase, run
                    run = []

    def _fillers(self) -> dict[str, int]:
        found: Counter[str] = Counter()
        for phrase, run in self._loose():
            said = [fold(phrase["spoken"][word]) for word in run]
            found.update(word for word in said if word in FILLERS)
            found["o sea"] += sum(pair == ("o", "sea") for pair in zip(said, said[1:]))
        return {word: count for word, count in found.most_common(8) if count}

    def _added(self) -> list[dict]:
        found = []
        for phrase, run in self._loose():
            said = [phrase["spoken"][word] for word in run]
            if sum(fold(word) not in FILLERS for word in said) >= 5:
                found.append({"at_ms": self._when(phrase, run[0]), "text": " ".join(said)[:400]})
        return found[:20]

    def _pauses(self) -> list[dict]:
        found = [{"at_ms": before["end_ms"], "ms": after["start_ms"] - before["end_ms"]}
                 for before, after in zip(self.phrases, self.phrases[1:]) if after["start_ms"] - before["end_ms"] >= LONG_PAUSE_MS]
        return found[:60]

    def _section_times(self, lines: list[dict], seconds: float) -> list[dict]:
        """When each section began and how long it lasted, when it was said at all."""
        begun = []
        for number, section in enumerate(self.sections):
            end = self.sections[number + 1]["line"] if number + 1 < len(self.sections) else len(lines)
            at = min((row["at_ms"] for row in lines[section["line"]:end] if "at_ms" in row), default=None)
            begun.append(at)
        result = []
        for number, section in enumerate(self.sections):
            at = begun[number]
            later = [other for other in begun if other is not None and at is not None and other > at]
            result.append({"block": section["block"], "title": section["title"], "at_ms": at, "expected_ms": section["expected_ms"],
                           "ms": (min(later) if later else round(seconds * 1000)) - at if at is not None else None})
        return result
