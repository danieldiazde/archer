"""Parts of finished studies that stood out without being the registered question."""

import math

# Fewer events than this say little about a part.
SMALLEST = 100
# Half of what a 95% range leaves out, because only gains count.
LUCK = 0.025
# The common test decides a study's verdict on the part with one of these names. Their
# cuts, such as one trading group, sit further down and can be leads.
MAIN = ("main", "first", "second")
NOTE = (
    "Effects are after costs. Parts overlap, because they cut the same events in other "
    "ways, so several leads of one study are often one and the same, and twice as many as "
    "by luck is common. Where only_companies is true, the range leaves out luck in the "
    "period itself. A lead may only be tested on other stocks or other years."
)


def find(results: dict[str, dict]) -> dict:
    """Parts that earned something beyond luck, in studies that did not pass.

    A range below zero is no lead. Costs alone put a worthless idea there.
    """
    studies, leads, looked_at = [], [], 0
    for study, result in sorted(results.items()):
        try:
            verdict = result["verdict"]
            if not isinstance(verdict, str):
                raise ValueError("No verdict.")
            # A test from a form says itself what became of each sign. Its older years
            # only search, so what stands out there is no lead.
            parts = [] if "signs" in result else list(_parts(result, ""))
        except KeyError, TypeError, ValueError:
            verdict, parts = None, []
        # A study that passed gives no leads, so its parts are no chances for luck.
        chances = [
            part
            for part in parts
            if verdict != "pass"
            and part["part"] not in MAIN
            and part["events"] >= SMALLEST
        ]
        good = [{"study": study} | part for part in chances if part["low_bp"] > 0]
        looked_at += len(chances)
        leads += good
        line = {"study": study, "verdict": verdict, "looked_at": len(chances)}
        studies.append(line | {"leads": len(good)})
    leads.sort(key=lambda lead: (-_clearness(lead), lead["study"], lead["part"]))
    return {
        "studies": studies,
        "looked_at": looked_at,
        "by_luck": round(LUCK * looked_at, 1),
        "leads": leads,
        "note": NOTE,
    }


def _parts(node: object, path: str, covers: str | None = None):
    """Every judged part anywhere in a result, named by where it sits."""
    if isinstance(node, list):
        for i, child in enumerate(node):
            yield from _parts(child, f"{path}/{i}".lstrip("/"), covers)
    if not isinstance(node, dict):
        return
    # A cut by group does not repeat what its whole part says about the range.
    covers = node.get("range_covers", covers)
    keys = ("main_bp", "low_bp", "high_bp")
    # A group without events has no numbers, and older studies have another shape.
    if "events" in node and all(node.get(key) is not None for key in keys):
        events = node["events"]
        effect, low, high = (node[key] for key in keys)
        if not all(math.isfinite(x) for x in (events, effect, low, high)) or low > high:
            raise ValueError(f"Bad numbers in {path}.")
        yield {
            "part": path,
            "events": events,
            "effect_bp": effect,
            "low_bp": low,
            "high_bp": high,
            "only_companies": covers == "companies",
        }
    for key, child in node.items():
        yield from _parts(child, f"{path}/{key}".lstrip("/"), covers)


def _clearness(lead: dict) -> float:
    """How far the range is from zero, in half-widths of the range."""
    half = (lead["high_bp"] - lead["low_bp"]) / 2
    return lead["low_bp"] / half if half else math.inf
