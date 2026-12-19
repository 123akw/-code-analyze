from __future__ import annotations

import hashlib

from code_analyze.chunks import estimate, make_chunks
from code_analyze.metrics import Func

from conftest import make_sf


def test_small_file_is_one_chunk(sf):
    assert [(c.start, c.end) for c in make_chunks(sf(lines=300), (), 1200)] == [(1, 300)]


def test_cuts_on_function_boundaries(sf):
    funcs = tuple(Func(f"f{i}", i * 500 + 1, i * 500 + 500, 1, 500, 0) for i in range(6))   # 3000 行
    cs = make_chunks(sf(lines=3000), funcs, 1200)
    assert [(c.start, c.end) for c in cs] == [(1, 1000), (1001, 2000), (2001, 3000)]


def test_never_cuts_inside_a_function_that_fits(sf):
    funcs = (Func("a", 1, 900, 1, 900, 0), Func("b", 901, 1700, 1, 800, 0), Func("inner", 950, 1000, 1, 50, 1))
    cs = make_chunks(sf(lines=1700), funcs, 1200)
    assert [(c.start, c.end) for c in cs] == [(1, 900), (901, 1700)]


def test_huge_function_is_hard_cut_and_everything_is_covered(sf):
    cs = make_chunks(sf(lines=2600), (Func("big", 1, 2600, 1, 2600, 0),), 1200)
    assert cs[0].start == 1 and cs[-1].end == 2600
    assert all(a.end + 1 == b.start for a, b in zip(cs, cs[1:]))
    assert max(c.end - c.start + 1 for c in cs) <= 1200


def test_digest_is_of_the_chunk_text_and_empty_file_has_no_chunks(tmp_path):
    one = make_sf(tmp_path, "a.py", "x = 1\ny = 2\n")
    c, = make_chunks(one, (), 1200)
    assert (c.file, c.digest) == ("a.py", hashlib.sha256(b"x = 1\ny = 2").hexdigest())
    assert make_chunks(make_sf(tmp_path, "e.py", ""), (), 1200) == []


def test_estimate(sf):
    cs = make_chunks(sf(lines=3000), (), 1200)
    assert estimate(cs, {cs[0].digest}) == {"lines": 3000, "chunks": 3, "cached_chunks": 1, "minutes": 3}
    assert estimate(cs, {c.digest for c in cs})["minutes"] == 0
