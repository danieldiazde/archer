"""Keep only the text a person would see on the page."""

import re
from dataclasses import dataclass
from html.parser import HTMLParser

HIDDEN = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?![.\d]*[1-9])", re.I
)
SKIP = {"script", "style", "head", "title", "ix:header", "noscript", "template"}
VOID = {"br", "hr", "img", "input", "meta", "link", "col", "wbr", "area", "base"}
CELL = {"td", "th"}
BLOCK = {"p", "div", "tr", "li", "br", "table", "hr", *(f"h{i}" for i in range(1, 7))}
# Text that speaks to a model has no place in a release.
ORDERS = re.compile(
    r"\b(ignore|disregard|forget)\b.{0,30}\b(previous|prior|above|earlier)\b.{0,20}"
    r"\b(instruction|prompt|rule|message)s?\b|\bsystem prompt\b|"
    r"\byou are (now )?an? (ai|language model|assistant)\b",
    re.I | re.S,
)


@dataclass(frozen=True)
class Release:
    text: str
    hidden: int
    orders: bool


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.open: list[tuple[str, bool]] = []
        self.seen: list[str] = []
        self.unseen: list[str] = []

    def separate(self, tag: str) -> None:
        if tag in BLOCK or tag in CELL:
            for part in (self.seen, self.unseen):
                part.append("\n" if tag in BLOCK else " ")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.separate(tag)
        if tag in VOID:
            return
        found = dict(attrs)
        hide = tag in SKIP or "hidden" in found
        hide = hide or bool(HIDDEN.search(found.get("style") or ""))
        self.open.append((tag, hide or bool(self.open and self.open[-1][1])))

    def handle_endtag(self, tag: str) -> None:
        self.separate(tag)
        # Filings often leave tags open. Close back to the matching one.
        for i in range(len(self.open) - 1, -1, -1):
            if self.open[i][0] == tag:
                del self.open[i:]
                return

    def handle_data(self, data: str) -> None:
        hidden = bool(self.open and self.open[-1][1])
        if hidden and any(tag in SKIP for tag, _ in self.open):
            return
        (self.unseen if hidden else self.seen).append(data)


def clean(page: str) -> Release:
    parser = _Page()
    parser.feed(page)
    parser.close()
    lines = (" ".join(x.split()) for x in "".join(parser.seen).split("\n"))
    text = "\n".join(x for x in lines if x)
    unseen = " ".join("".join(parser.unseen).split())
    return Release(
        text=text,
        hidden=len(unseen),
        orders=bool(ORDERS.search(text) or ORDERS.search(unseen)),
    )
