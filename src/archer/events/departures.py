"""A fixed rule for filings that announce a chief executive's departure.

Item 5.02 also covers directors, appointments and pay, so the item alone says little.
The rule reads one sentence at a time. It will miss some departures and catch some
that are not. An AI reader has to beat it on the same filings.
"""

import re

VERSION = "1"
ROLE = re.compile(
    r"\b(chief executive officer|principal executive officer|CEO)\b", re.I
)
LEAVES = re.compile(
    r"\b(resign\w*|retire\w*|step(s|ped|ping)? down|depart\w*|terminat\w*|"
    r"remov(al|ed)|ceas\w*|transition\w* from)\b",
    re.I,
)
# Contract terms and biographies use the same words about other times and jobs.
OTHER = re.compile(
    r"\b(agreement|severance|award\w*|vest\w*|if|in the event|for cause|good reason|"
    r"previously|formerly|prior to|has served|until (19|20)\d\d|(from|since) (19|20)\d\d)"
    r"\b",
    re.I,
)
SENTENCE = re.compile(r"(?<=[.;])\s+(?=[A-Z])|\n")
# Keep initials and titles from ending a sentence early.
SHORT = re.compile(r"\b(Mr|Ms|Mrs|Dr|Jr|Sr|Inc|Corp|Co|Ltd|No|[A-Z])\.\s")


def departure(text: str) -> str | None:
    """Return the first sentence that announces a departure."""
    for sentence in SENTENCE.split(SHORT.sub(r"\1 ", text)):
        if ROLE.search(sentence) and LEAVES.search(sentence):
            if not OTHER.search(sentence):
                return sentence.strip()[:500]
    return None
