from __future__ import annotations

import pytest

from code_analyze.chunks import Chunk
from code_analyze.knowledge import load_checklist
from code_analyze.metrics import Func
from code_analyze.validate import FINDINGS_SCHEMA, Finding, dedupe, fingerprint, locate_quote, validate

ITEMS = {i.id: i for i in load_checklist()}
LINES = ["for order in orders:", "    try:", "        charge(order)", "    except ChargeError as e:",
         "        order.mark_failed(str(e))", "        continue"]
RAW = dict(item="G3", severity="high", file="b.py", line=5, quote="order.mark_failed(str(e))",
           title="t", how="h", first_seen_by="customer", fix="f")


def chunk(file, start, end):
    return Chunk(file=file, start=start, end=end, digest="d")


def finding(**kw):
    base = dict(fingerprint="fp", item="G3", layer="guard", severity="high", file="b.py", line=5, function="run",
                quote="q", title="t", how="h", first_seen_by="customer", fix="f", case="c")
    return Finding(**{**base, **kw})


def test_keeps_valid_and_fills_from_checklist():
    kept, dropped = validate([RAW], chunk("b.py", 1, 6), LINES, (Func("run", 1, 6, 3, 6, 2),), ITEMS)
    assert dropped == 0 and (kept[0].layer, kept[0].function, kept[0].line) == ("guard", "run", 5)
    assert kept[0].case == ITEMS["G3"].case and kept[0].fingerprint == fingerprint("G3", "b.py", "run")
    assert kept[0].quote == "order.mark_failed(str(e))" and kept[0].status == "active"


def test_wrong_line_is_relocated_when_quote_is_unique():
    kept, _ = validate([{**RAW, "line": 1}], chunk("b.py", 1, 6), LINES, (), ITEMS)
    assert kept[0].line == 5 and kept[0].function == "<module>"


@pytest.mark.parametrize("patch", [{"quote": "does_not_exist()"}, {"item": "Z9"}, {"severity": "critical"},
                                   {"first_seen_by": "nobody"}, {"file": "other.py"}, {"quote": ""},
                                   {"title": ""}, {"quote": None}, {"line": "abc", "quote": "nope()"}, {"how": 5}])
def test_drops_invalid(patch):
    assert validate([{**RAW, **patch}], chunk("b.py", 1, 6), LINES, (), ITEMS) == ([], 1)


def test_drops_non_dict_and_missing_fields():
    assert validate(["oops", {"item": "G3"}, None], chunk("b.py", 1, 6), LINES, (), ITEMS) == ([], 3)


def test_drops_finding_located_outside_the_chunk():
    assert validate([RAW], chunk("b.py", 1, 3), LINES, (), ITEMS) == ([], 1)


def test_innermost_function_wins_and_dot_slash_is_normalised():
    funcs = (Func("outer", 1, 6, 3, 6, 2), Func("inner", 4, 6, 1, 3, 1))
    kept, _ = validate([{**RAW, "file": "./b.py"}], chunk("b.py", 1, 6), LINES, funcs, ITEMS)
    assert kept[0].function == "inner" and kept[0].file == "b.py"


def test_fingerprint_survives_line_shift():
    a, _ = validate([RAW], chunk("b.py", 1, 6), LINES, (Func("run", 1, 6, 3, 6, 2),), ITEMS)
    b, _ = validate([{**RAW, "line": 8}], chunk("b.py", 1, 9), ["", "", ""] + LINES, (Func("run", 4, 9, 3, 6, 2),), ITEMS)
    assert a[0].fingerprint == b[0].fingerprint and len(a[0].fingerprint) == 12


def test_locate_quote():
    lines = ["a = 1", "send(x)", "b = 2", "send(x)", "c = 3", "", "", "", "", "", "", "only_here()"]
    assert locate_quote(lines, "send(x)", 4, 1, 12) == 4                    # 附近有两处，取离得最近的
    assert locate_quote(lines, "send(x)", 2, 1, 12) == 2
    assert locate_quote(lines, "  only_here( )".replace("( )", "()"), 1, 1, 12) == 12    # 不在附近但全范围只有一处
    assert locate_quote(["send(x)"] + [""] * 20 + ["send(x)"], "send(x)", 11, 1, 22) is None   # 不在附近且不止一处
    assert locate_quote(lines, "\n\n   only_here()\nmore", 12, 1, 12) == 12  # 取引用的第一行非空文字
    assert locate_quote(lines, "}", 1, 1, 12) is None and locate_quote(lines, "   ", 1, 1, 12) is None
    assert locate_quote(["x  =   compute( 1 )"], "x = compute( 1 )", 1, 1, 1) == 1          # 空白归一


def test_dedupe_keeps_highest_severity():
    lo, hi = finding(severity="low", line=3), finding(severity="high", line=9)
    assert dedupe([lo, hi]) == [hi]
    first, second = finding(line=9), finding(line=3)
    assert dedupe([first, second]) == [second]
    other = finding(fingerprint="zz")
    assert dedupe([other, lo, hi]) == [other, hi]


def test_schema_is_strict_enough_for_structured_output():
    obj = FINDINGS_SCHEMA["properties"]["findings"]["items"]
    assert sorted(obj["required"]) == sorted(obj["properties"]) == sorted(
        ["item", "severity", "file", "line", "quote", "title", "how", "first_seen_by", "fix"])
    assert obj["additionalProperties"] is False and FINDINGS_SCHEMA["additionalProperties"] is False
