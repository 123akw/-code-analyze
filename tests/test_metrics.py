from __future__ import annotations

import json

from code_analyze.config import Config
from code_analyze.files import list_source_files
from code_analyze.metrics import churn_counts, duplicate_ratios, measure_file, measure_repo

from conftest import make_sf

PY = '''import requests
def fetch(order, retries=3):
    for i in range(retries):
        try:
            if order.ok:
                if order.route:
                    for leg in order.legs:
                        if leg.active:
                            return requests.get(leg.url).json()
        except Exception:
            pass
    return None
'''
TS = '''export function shouldPush(kind: string, n: number): boolean {
  if (kind === "A" || kind === "B") {
    for (let i = 0; i < n; i++) { if (i % 2) { return false; } }
  }
  return true;
}
'''


def test_python_and_typescript(tmp_path):
    f = measure_file(make_sf(tmp_path, "a.py", PY))[0]
    assert (f.name, f.start, f.end, f.ccn, f.nesting) == ("fetch", 2, 12, 7, 6)
    g = measure_file(make_sf(tmp_path, "b.ts", TS))[0]
    assert (g.name, g.ccn) == ("shouldPush", 5)


def test_duplicates_are_symmetric_and_deterministic(tmp_path):
    block = "".join(f"total_{i} = compute(i, {i})\n" for i in range(8))
    a = make_sf(tmp_path, "a.py", block + "x = 1\n")
    b = make_sf(tmp_path, "b.py", "y = 2\n" + block)
    c = make_sf(tmp_path, "c.py", "z = 3\nw = 4\n")
    r = duplicate_ratios([a, b, c])
    assert r["a.py"] > 0.8 and r["b.py"] > 0.8 and r["c.py"] == 0
    assert r == duplicate_ratios([c, b, a])


def test_churn_counts_commits(git_repo):
    assert churn_counts(git_repo, 90) == {"a.py": 3, "b.py": 1}


def test_churn_none_without_git(tmp_path):
    assert churn_counts(tmp_path, 90) is None


def test_measure_repo_aggregates_and_handles_broken_source(tmp_path):
    (tmp_path / "a.py").write_text(PY)
    (tmp_path / "broken.py").write_text("def (:\n   ]]] ((\n")
    (tmp_path / "empty.py").write_text("")
    cfg = Config()
    ms = {m.path: m for m in measure_repo(tmp_path, list_source_files(tmp_path, cfg), cfg)}
    a = ms["a.py"]
    assert (a.lines, a.max_ccn, a.max_func_lines, a.max_nesting, a.churn, a.dup_ratio) == (12, 7, 11, 6, None, 0)
    assert ms["empty.py"].funcs == () and ms["empty.py"].max_ccn == 0
    assert ms["broken.py"].lines == 2


def test_measure_repo_cache_skips_unchanged_files(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text(PY)
    (tmp_path / "b.ts").write_text(TS)
    cfg, cache = Config(), tmp_path / "state" / "metrics.json"
    first = measure_repo(tmp_path, list_source_files(tmp_path, cfg), cfg, cache)
    assert len(json.loads(cache.read_text())["funcs"]) == 2

    calls = []
    import code_analyze.metrics as m
    real = m.measure_file
    monkeypatch.setattr(m, "measure_file", lambda sf: calls.append(sf.path) or real(sf))
    (tmp_path / "b.ts").write_text(TS + "\nexport const x = 1;\n")
    second = measure_repo(tmp_path, list_source_files(tmp_path, cfg), cfg, cache)
    assert calls == ["b.ts"]
    assert second[0] == first[0]

    cache.write_text("{broken")
    assert measure_repo(tmp_path, list_source_files(tmp_path, cfg), cfg, cache)[0] == first[0]
