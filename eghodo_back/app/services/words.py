"""
The three things the AI writes: the text about a house, how to fix a snag, and what a site note
means. It never measures anything, and an answer with a number that we did not give it is refused.
"""

import json

from app.utils.text_action import clean, clean_lines, numbers_in

TRADES = ("blockwork", "concrete", "plaster", "carpentry", "tiling", "painting", "plumbing", "electrical", "windows",
          "roofing", "other")  # fmt: skip
KINDS = ("missing", "misplaced", "dimensional", "installation", "finish", "extra")
SEVERITIES = ("critical", "major", "minor")

COPY_RULES = """You write the short text beside a 3D walkthrough of a house that is not built yet. The reader may buy it, often from abroad.
headline: at most 8 words, about what is special in this plan.
text: 2 short paragraphs in plain English, about how the rooms connect and what daily life in them is like.
Use only the facts given. Do not mention price, location, finishes, security, power or anything else that is not in the facts. Any number must be one from the facts."""  # noqa: E501
COPY_SCHEMA = {
    "type": "object",
    "properties": {"headline": {"type": "string"}, "text": {"type": "string"}},
    "required": ["headline", "text"],
    "additionalProperties": False,
}

FIX_RULES = """You help a site engineer in Nigeria. A laser scan of a new house was compared with its drawing. For each problem in the list, write how to put it right.
steps: 2 to 4 short sentences, each one thing to do, in order. Start with what to check before breaking anything. If a wall that may carry load has to move or come down, the first step is to ask the structural engineer.
Do not write any measurement that is not in the problem itself."""  # noqa: E501
FIX_SCHEMA = {
    "type": "object",
    "properties": {
        "fixes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "number": {"type": "integer"},
                    "steps": {"type": "array", "items": {"type": "string"}},
                    "trade": {"type": "string", "enum": list(TRADES)},
                },
                "required": ["number", "steps", "trade"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["fixes"],
    "additionalProperties": False,
}

NOTE_RULES = """You sort notes that site inspectors type while walking through a new house. A note may be in Nigerian English or Pidgin.
title: the problem in at most 12 plain words.
kind: "missing" if something is not there, "misplaced" if it is in the wrong place, "dimensional" if a size is wrong, "installation" if it was put in badly, "finish" for paint, plaster, tiles and cleaning, "extra" if it should not be there.
severity: "critical" if it is unsafe or stops people from moving in, "major" if it must be fixed before handover, "minor" for small finishing work.
trade: who fixes it.
room: the room from the list that the note is about, or "" if it does not say."""  # noqa: E501


def about_house(ask, house):
    """Returns {headline, text}, or None when the answer had to be refused."""
    facts = {
        "house": house["name"],
        "floors": [
            {"floor": storey["name"], "rooms": [
                {"room": room["name"], "size_m2": round(room["area"]), "metres": f"{room['length']:.1f} by {room['width']:.1f}"}
                for room in storey["rooms"]]}
            for storey in house["plan"]["storeys"]
        ],
    }  # fmt: skip
    facts = json.dumps(facts, ensure_ascii=False)
    answer = ask(COPY_RULES, facts, COPY_SCHEMA)
    if not answer:
        return None
    headline, text = clean(answer.get("headline"), 90), clean_lines(answer.get("text"), 1500)
    # Small numbers may be counted from the list, such as "three bedrooms" written as 3.
    known = numbers_in(facts) | {str(number) for number in range(1, 13)}
    if not headline or not text or numbers_in(f"{headline} {text}") - known:
        return None
    return {"headline": headline, "text": text}


def fixes(ask, snags):
    """Better steps for each snag, by its id. The plain steps stay where an answer is not usable."""
    found = {}
    for start in range(0, len(snags), 10):
        part = snags[start : start + 10]
        lines = [f"{number}. {snag['text']} ({snag['severity']})" for number, snag in enumerate(part, 1)]
        answer = ask(FIX_RULES, "\n".join(lines), FIX_SCHEMA) or {}
        for fix in answer.get("fixes") or []:
            if (
                not isinstance(fix, dict)
                or not isinstance(fix.get("number"), int)
                or not 1 <= fix["number"] <= len(part)
            ):
                continue
            snag = part[fix["number"] - 1]
            steps = [clean(step, 300) for step in fix.get("steps") or []][:4]
            if steps and all(steps) and not numbers_in(" ".join(steps)) - numbers_in(snag["text"]):
                trade = fix.get("trade")
                found[snag["_id"]] = {"steps": steps, "trade": trade if trade in TRADES else "other"}
    return found


def sort_note(ask, note, rooms):
    names = list(dict.fromkeys(room["name"] for room in rooms))
    schema = {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "kind": {"type": "string", "enum": list(KINDS)},
            "severity": {"type": "string", "enum": list(SEVERITIES)},
            "trade": {"type": "string", "enum": list(TRADES)},
            "room": {"type": "string", "enum": ["", *names]},
        },
        "required": ["title", "kind", "severity", "trade", "room"],
        "additionalProperties": False,
    }
    answer = ask(NOTE_RULES, f"Rooms: {', '.join(names)}\nNote: {note}", schema)
    if not answer or numbers_in(answer.get("title")) - numbers_in(note):
        return None
    title = clean(answer.get("title"), 160)
    good = answer.get("kind") in KINDS and answer.get("severity") in SEVERITIES and answer.get("trade") in TRADES
    if not title or not good:
        return None
    room = next((room for room in rooms if room["name"] == answer.get("room")), None)
    found = {"text": title, "kind": answer["kind"], "severity": answer["severity"], "trade": answer["trade"]}
    return found | ({"room": room["id"], "room_name": room["name"], "storey": room["storey"]} if room else {})


# What to do when there is no AI. The first words of `what` pick the steps.
PLAIN_FIXES = {
    "wall_place": ("blockwork", ["Measure the wall by hand from two fixed corners.",
                                 "Ask the architect whether the rooms still work with the wall here.",
                                 "Correct the drawing, or take the wall down and build it on the right line."]),
    "wall_lean": ("blockwork", ["Check the lean by hand with a plumb line or a long level.",
                                "Ask the structural engineer if the wall carries load.",
                                "Straighten it with plaster if the engineer allows it, or rebuild the wall."]),
    "wall_bumps": ("plaster", ["Hold a straight edge on the wall and mark the high spots.",
                               "Cut back the high spots and plaster the wall level."]),
    "wall_missing": ("blockwork", ["Check on site that the wall is not there.", "Build it on the line in the drawing."]),
    "floor": ("concrete", ["Check the floor with a long level.", "Level it with screed, or grind the high spots, before the tiles go on."]),
    "ceiling": ("plaster", ["Measure from the floor to the ceiling in all four corners.",
                            "Check what sits above the ceiling, then lift, lower or level it."]),
    "opening_blocked": ("blockwork", ["Check on the latest drawing that this opening is still wanted.",
                                      "Ask the structural engineer about the lintel, then cut the opening."]),
    "opening_sill": ("blockwork", ["Measure the sill from the finished floor level.",
                                   "Cut it down or build it up before the window is ordered."]),
    "opening_head": ("blockwork", ["Measure the head from the finished floor level.",
                                   "Ask the structural engineer before cutting near the lintel."]),
    "opening": ("blockwork", ["Measure the opening by hand at the top, middle and bottom.",
                              "Cut it back or build it up before the frame is ordered."]),
    "extra": ("blockwork", ["Check on site what it is.", "If it is a column, ask the structural engineer. If it is not wanted, take it down."]),
}  # fmt: skip


def plain_fix(what):
    trade, steps = next((fix for start, fix in PLAIN_FIXES.items() if what.startswith(start)), ("other", []))
    return {"trade": trade, "steps": steps}
