from __future__ import annotations

import json
from pathlib import Path

import pytest

from code_analyze.backend import BackendError
from code_analyze.chunks import Chunk
from code_analyze.config import Config
from code_analyze.deep import DeepStore, build_prompt, run_deep
from code_analyze.files import resolve_target
from code_analyze.knowledge import load_checklist

from fakes import FakeBackend

ITEM_LIST = load_checklist()
SRC = """def run(orders):
    for order in orders:
        try:
            charge(order)
        except ChargeError as e:
            order.mark_failed(str(e))
            continue
"""
RAW = dict(item="G3", severity="high", file="b.py", line=6, quote="order.mark_failed(str(e))",
           title="批量没有熔断", how="同一个错会连着出", first_seen_by="customer", fix="连续失败就停")
RAW_IN_CHUNK1 = dict(item="G1", severity="medium", file="big.py", line=2, quote="x = 1",
                     title="t", how="h", first_seen_by="internal", fix="f")


def snapshot(root: Path, skip: str = "") -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and not (skip and skip in p.relative_to(root).parts)}


def make_project(root: Path, rel: str, text: str) -> dict:
    root.mkdir(exist_ok=True)
    (root / rel).write_text(text)
    cfg = Config()
    return dict(root=root, targets=resolve_target(root, rel, cfg), items=ITEM_LIST, cfg=cfg, store=DeepStore(root / ".code-analyze"))


@pytest.fixture
def project(tmp_path):
    return make_project(tmp_path / "proj", "b.py", SRC)


@pytest.fixture
def big_project(tmp_path):            # 6 个 500 行的函数 → 3 块，每块 1000 行
    text = "".join(f"def f{i}():\n" + "    x = 1\n" * 499 for i in range(6))
    return make_project(tmp_path / "big", "big.py", text)


def test_one_file_one_call_and_result_shape(project):
    be = FakeBackend([{"findings": [RAW, {**RAW, "quote": "not in the file()"}]}])
    fd, = run_deep(**project, backend=be)
    assert (fd.path, fd.status, fd.covered, fd.uncovered, fd.dropped, fd.backend) == ("b.py", "checked", [(1, 7)], [], 1, "fake:1")
    assert fd.digest == project["targets"][0].digest and fd.commit is None and fd.checked_at.endswith("Z")
    f, = fd.findings
    assert (f.item, f.line, f.function, f.layer) == ("G3", 6, "run", "guard")
    assert project["store"].load_state() == {"b.py": fd}


def test_cache_hit_makes_no_call(project):
    be = FakeBackend([{"findings": [RAW]}])
    first, = run_deep(**project, backend=be)
    second, = run_deep(**project, backend=be)
    assert len(be.calls) == 1 and second.findings == first.findings


def test_force_calls_again(project):
    be = FakeBackend([{"findings": []}, {"findings": []}])
    run_deep(**project, backend=be)
    run_deep(**project, backend=be, force=True)
    assert len(be.calls) == 2


def test_cache_is_per_backend_per_declarations_and_per_content(project):
    be = FakeBackend([{"findings": []}] * 4)
    run_deep(**project, backend=be)
    run_deep(**project, backend=FakeBackend([{"findings": []}], id="other:1"))          # 换了后端：不通用
    assert len(be.calls) == 1
    project["cfg"].alert_entrypoints = ["notify.push"]
    run_deep(**project, backend=be)                                                     # 声明变了：重查
    assert len(be.calls) == 2
    (project["root"] / "b.py").write_text(SRC + "\n# changed\n")
    project["targets"] = resolve_target(project["root"], "b.py", project["cfg"])
    run_deep(**project, backend=be)                                                     # 代码变了：重查
    assert len(be.calls) == 3


def test_stop_between_chunks_gives_partial(big_project):          # 3 块
    be = FakeBackend([{"findings": []}] * 3)
    n = iter([False, True])
    fd, = run_deep(**big_project, backend=be, should_stop=lambda: next(n, True))
    assert fd.status == "partial" and fd.covered == [(1, 1000)] and fd.uncovered == [(1001, 3000)]
    assert len(be.calls) == 1


def test_timeout_keeps_done_chunks(big_project):
    be = FakeBackend([{"findings": [RAW_IN_CHUNK1]}, BackendError("timeout", "超时了"), {"findings": []}])
    events = []
    fd, = run_deep(**big_project, backend=be, on_event=events.append)
    assert fd.status == "partial" and fd.uncovered == [(1001, 2000)] and len(fd.findings) == 1
    assert fd.covered == [(1, 1000), (2001, 3000)]
    assert [e for e in events if e["event"] == "error"] == [{"event": "error", "kind": "timeout", "message": "超时了"}]


def test_two_failures_in_a_row_stop(big_project):
    be = FakeBackend([BackendError("timeout"), BackendError("bad_output"), {"findings": []}])
    fd, = run_deep(**big_project, backend=be)
    assert len(be.calls) == 2 and fd.uncovered == [(1, 3000)]


def test_failures_that_are_not_in_a_row_do_not_stop(tmp_path):
    text = "".join(f"def f{i}():\n" + "    x = 1\n" * 499 for i in range(10))            # 5 块
    p = make_project(tmp_path / "five", "big.py", text)
    be = FakeBackend([BackendError("failed"), {"findings": []}, BackendError("timeout"), {"findings": []}, {"findings": []}])
    fd, = run_deep(**p, backend=be)
    assert len(be.calls) == 5 and fd.uncovered == [(1, 1000), (2001, 3000)]


def test_answer_without_findings_list_counts_as_bad_output(project):
    events = []
    fd, = run_deep(**project, backend=FakeBackend([{"oops": 1}]), on_event=events.append)
    assert fd.status == "partial" and [e["kind"] for e in events if e["event"] == "error"] == ["bad_output"]


def test_not_found_raises(project):
    with pytest.raises(BackendError):
        run_deep(**project, backend=FakeBackend([BackendError("not_found")]))


def test_project_untouched_outside_state_dir(project):
    before = snapshot(project["root"])
    run_deep(**project, backend=FakeBackend([{"findings": [RAW]}]))
    assert snapshot(project["root"], skip=".code-analyze") == before
    assert (project["root"] / ".code-analyze" / "state.json").is_file()


def test_events(big_project):
    events = []
    be = FakeBackend([{"findings": [RAW_IN_CHUNK1]}, {"findings": []}, {"findings": []}])
    run_deep(**big_project, backend=be, on_event=events.append)
    assert events[0] == {"event": "start", "chunks": 3, "cached": 0}
    assert events[1] == {"event": "chunk", "file": "big.py", "done": 1, "total": 3, "findings": 1, "cached": False}
    assert events[-1] == {"event": "file", "path": "big.py", "status": "checked"}
    again = []
    run_deep(**big_project, backend=be, on_event=again.append)
    assert again[0] == {"event": "start", "chunks": 3, "cached": 3} and all(e["cached"] for e in again if e["event"] == "chunk")


def test_run_with_nothing_covered_keeps_the_earlier_result(project):
    be = FakeBackend([{"findings": [RAW]}, BackendError("timeout")])
    done, = run_deep(**project, backend=be)
    failed, = run_deep(**project, backend=be, force=True)
    assert failed.status == "partial" and failed.covered == []
    assert project["store"].load_state()["b.py"] == done


def test_directory_target_and_stop_leaves_later_files_alone(tmp_path):
    root = tmp_path / "multi"
    root.mkdir()
    for name in ("a.py", "b.py"):
        (root / name).write_text(SRC)
    cfg = Config()
    args = dict(root=root, targets=resolve_target(root, ".", cfg), items=ITEM_LIST, cfg=cfg, store=DeepStore(tmp_path / "state"))
    n = iter([False, True])
    out = run_deep(**args, backend=FakeBackend([{"findings": []}]), should_stop=lambda: next(n, True))
    assert [(fd.path, fd.status) for fd in out] == [("a.py", "checked"), ("b.py", "partial")]
    assert not (root / ".code-analyze").exists()


def test_commit_is_recorded_in_a_git_repo(git_repo):
    cfg = Config()
    args = dict(root=git_repo, targets=resolve_target(git_repo, "a.py", cfg), items=ITEM_LIST, cfg=cfg, store=DeepStore(git_repo / ".code-analyze"))
    fd, = run_deep(**args, backend=FakeBackend([{"findings": []}]))
    assert fd.commit and len(fd.commit) == 40


def test_state_dir_gets_a_gitignore_and_survives_a_broken_state_file(project):
    run_deep(**project, backend=FakeBackend([{"findings": []}]))
    state_dir = project["root"] / ".code-analyze"
    assert (state_dir / ".gitignore").read_text().split() == ["cache/", "report.json"]
    (state_dir / "state.json").write_text("{broken")
    assert DeepStore(state_dir).load_state() == {}
    assert json.loads(next((state_dir / "cache" / "chunks").glob("*.json")).read_text()) == {"raw": [], "start": 1}


def test_prompt_names_range_and_declarations():
    p = build_prompt(ITEM_LIST, Chunk("b.py", 1, 6, "d"), Config(alert_entrypoints=["notify.push"], guard_helpers=["with_idempotency"]))
    assert "b.py" in p and "第 1" in p and "notify.push" in p and "G3" in p and "with_idempotency" in p
    for item in ITEM_LIST:
        assert item.id in p and item.not_a_problem[0] in p
    assert "{{" not in p


def test_prompt_carries_numbered_code_when_given():
    p = build_prompt(ITEM_LIST, Chunk("b.py", 3, 4, "d"), Config(), code_lines=["a()", "b()", "c()", "d()"])
    assert "3: c()" in p and "4: d()" in p and "2: b()" not in p


def _edit(project, change):
    path = project["root"] / "big.py"
    path.write_text(change(path.read_text()))
    return {**project, "targets": resolve_target(project["root"], "big.py", project["cfg"])}


def test_a_line_added_at_the_top_only_rechecks_that_part(big_project):
    third = {**RAW_IN_CHUNK1, "line": 2002}
    run_deep(**big_project, backend=FakeBackend([{"findings": []}, {"findings": []}, {"findings": [third]}]))
    be = FakeBackend([{"findings": []}])
    fd, = run_deep(**_edit(big_project, lambda t: "import os\n" + t), backend=be)
    assert len(be.calls) == 1 and fd.status == "checked"
    f, = fd.findings                                  # 没变的那块往下挪了一行，用的是上次的答案，行号要跟着挪
    assert f.line == 2003 and f.function == "f4"


def test_answers_cached_by_older_versions_are_still_used(big_project):
    from code_analyze.chunks import make_chunks
    from code_analyze.deep import declarations_of
    from code_analyze.knowledge import checklist_version
    from code_analyze.metrics import measure_file
    sf, store = big_project["targets"][0], big_project["store"]
    for c in make_chunks(sf, measure_file(sf), big_project["cfg"].chunk_max_lines):
        old = store.old_chunk_key(c, checklist_version(ITEM_LIST), "fake:1", declarations_of(big_project["cfg"]))
        store.chunk_dir.mkdir(parents=True, exist_ok=True)
        (store.chunk_dir / f"{old}.json").write_text(json.dumps({"raw": []}))
    be = FakeBackend([])
    fd, = run_deep(**big_project, backend=be)
    assert be.calls == [] and fd.status == "checked"
    again = FakeBackend([{"findings": []}] * 3)       # 全部重查时，旧版本留下的答案也要一起扔掉
    run_deep(**big_project, backend=again, force=True)
    assert len(again.calls) == 3


def test_a_flat_big_file_edited_in_the_middle_only_pays_for_that_part(tmp_path):
    text = "".join(f"x{n} = {n}\n" for n in range(5000))
    project = make_project(tmp_path / "flat", "big.py", text)
    run_deep(**project, backend=FakeBackend([{"findings": []}] * 5))
    for at in (1500, 10, 4900):                       # 一次接一次地改，每次都只补查一块
        be = FakeBackend([{"findings": []}])
        def insert(t):
            lines = t.split("\n")
            return "\n".join(lines[:at] + ["y = 1"] + lines[at:])
        project = _edit(project, insert)
        fd, = run_deep(**project, backend=be)
        assert len(be.calls) == 1 and fd.uncovered == []


def test_estimate_and_deep_agree_on_what_is_left(tmp_path):
    project = make_project(tmp_path / "flat", "big.py", "".join(f"x{n} = {n}\n" for n in range(5000)))
    run_deep(**project, backend=FakeBackend([{"findings": []}] * 5))
    project = _edit(project, lambda t: "import os\n" + t)
    sf, store = project["targets"][0], project["store"]
    planned = store.plan(sf, (), project["cfg"].chunk_max_lines)
    from code_analyze.knowledge import checklist_version
    left = set(planned) - store.cached_chunks(planned, checklist_version(ITEM_LIST), "fake:1", [])
    assert [(c.start, c.end) for c in left] == [(1, 1)]          # 原来的五块都还在，只剩新加的那一行
