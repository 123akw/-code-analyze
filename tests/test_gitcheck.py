"""分支和提交体检：数字要对，不该说的不说。"""
from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import date
from pathlib import Path

import pytest

from code_analyze import gitcheck
from code_analyze.cli import main

from conftest import git

DAY = 86400
NOW = int(time.time())
TODAY = date(2026, 12, 22)


class Repo:
    """直接造提交对象，不碰工作区，几十个分支也很快。"""

    def __init__(self, root: Path):
        self.root = root
        git(root, "init", "-q", "-b", "main")
        (root / "a.py").write_text("x = 1\n")
        git(root, "add", "-A")
        self.tree = git(root, "write-tree").strip()
        self.tip = self.commit("feat: 开头", days=200)
        self.set("main", self.tip)

    def commit(self, subject: str, *parents: str, days: float = 1) -> str:
        when = f"{NOW - int(days * DAY)} +0000"
        env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when, "GIT_AUTHOR_NAME": "某同事", "GIT_COMMITTER_NAME": "某同事",
               "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_EMAIL": "t@example.com"}
        args = [x for p in parents for x in ("-p", p)]
        return subprocess.run(["git", "-C", str(self.root), "commit-tree", self.tree, *args, "-m", subject], env=env, check=True, capture_output=True, text=True).stdout.strip()

    def set(self, branch: str, commit: str) -> None:
        git(self.root, "update-ref", branch if branch.startswith("refs/") else f"refs/heads/{branch}", commit)

    def grow(self, subjects: list[str]) -> None:
        """一次造一串提交：一个个调 git 太慢。"""
        when, stream, parent = f"{NOW - DAY} +0000", [], self.tip
        for i, s in enumerate(subjects, 1):
            stream.append(f"commit refs/heads/main\nmark :{i}\ncommitter 某同事 <t@example.com> {when}\ndata {len(s.encode())}\n{s}\nfrom {parent}\n\n")
            parent = f":{i}"
        subprocess.run(["git", "-C", str(self.root), "fast-import", "--quiet", "--force"], input="".join(stream).encode(), check=True, capture_output=True)
        self.tip = git(self.root, "rev-parse", "refs/heads/main").strip()

    def check(self) -> dict:
        return gitcheck.check(self.root, today=TODAY, now=NOW)

    def ids(self) -> list[str]:
        return [n["id"] for n in self.check()["notes"]]


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    r = Repo(tmp_path)
    r.first = r.tip
    r.grow([f"feat: 第 {i} 件事" for i in range(25)])
    return r


def note(result: dict, id: str) -> dict:
    return next(n for n in result["notes"] if n["id"] == id)


def test_small_and_clean_repositories_are_not_teased(tmp_path):
    r = Repo(tmp_path)
    assert (r.check()["verdict"], r.check()["notes"]) == ("先不点评", [])
    r.grow([f"feat: 第 {i} 件事" for i in range(25)])
    got = r.check()
    assert got["verdict"] == "清爽" and got["notes"] == [] and got["say"] and got["branches"] == 0


def test_merged_branches(repo):
    for i in range(5):
        repo.set(f"done/{i}", repo.first)
    got = repo.check()
    n = note(got, "merged")
    assert got["verdict"] == "有点乱" and n["count"] == 5 and "至少 5 个" in n["fact"] and n["names"] == [f"done/{i}" for i in range(5)]


def test_branches_in_use_or_long_lived_are_never_called_deletable(repo, tmp_path_factory):
    for name in ("develop", "release/1.0", "staging", "using", "elsewhere"):
        repo.set(name, repo.first)
    repo.set("fresh", repo.tip)                       # 刚从主线开出来，还没提交
    git(repo.root, "symbolic-ref", "HEAD", "refs/heads/using")
    git(repo.root, "worktree", "add", "-q", str(tmp_path_factory.mktemp("w") / "x"), "elsewhere")
    assert repo.ids() == []


def test_a_local_copy_with_unmerged_work_is_not_merged(repo):
    for i in range(5):
        repo.set(f"refs/remotes/origin/w/{i}", repo.first)
        repo.set(f"w/{i}", repo.commit("feat: 还没推", repo.first))
    got = repo.check()
    assert got["branches"] == 5 and "merged" not in [n["id"] for n in got["notes"]]


def test_cold_branches_are_unmerged_and_untouched_for_90_days(repo):
    for i in range(3):
        repo.set(f"old/{i}", repo.commit("feat: 先放着", repo.first, days=120))
    repo.set("recent", repo.commit("feat: 刚动过", repo.first, days=60))
    assert repo.ids() == ["cold"] and note(repo.check(), "cold")["count"] == 3


def test_many_parallel_and_robot_names(repo):
    for i in range(30):
        repo.set(f"worktree-agent-a{i:02d}bc3f9", repo.commit("feat: 干活", repo.tip))
    got = repo.check()
    assert [n["id"] for n in got["notes"]] == ["many", "parallel", "robot"] and got["verdict"] == "挺乱"
    assert note(got, "many")["fact"] == "30 个分支。"


def test_readable_names_are_not_called_robotic(repo):
    names = ["feat/agent-login", "fix/issue-1234567", "release-notes-20261222", "claude/fix-login", "feat/decade", "docs/readme"]
    assert [n for n in names if gitcheck.is_robot_name(n)] == []
    assert all(gitcheck.is_robot_name(n) for n in ["worktree-agent-a81f3c09", "codex/task-7f21b6e", "claude/fix-login-x7Kd2"])


def test_far_behind(repo):
    repo.set("late", repo.commit("feat: 慢慢来", repo.first))
    repo.grow([f"feat: 又一件 {i}" for i in range(200)])
    n = note(repo.check(), "behind")
    assert n["fact"] == "late 落后主线 225 次提交。" and n["names"] == []


def test_commit_messages(repo):
    repo.grow(["修改", "fix", "update.", "更新", "WIP"] + ["fix: 调整样式"] * 5)
    got = repo.check()
    assert [n["id"] for n in got["notes"]] == ["vague", "repeat"]
    assert "5 次只写了" in note(got, "vague")["fact"] and note(got, "repeat")["fact"] == "「fix: 调整样式」出现了 5 次。"


def test_merging_main_back_and_forth(repo):
    for i in range(10):
        side = repo.commit(f"feat: 支线 {i}", repo.tip)
        repo.tip = repo.commit("Merge branch 'main' into feat/x", side, repo.tip)
    repo.set("main", repo.tip)
    assert repo.ids() == ["knot"]


def test_at_most_four_notes_but_the_verdict_counts_all(repo):
    for i in range(5):
        repo.set(f"done/{i}", repo.first)
        repo.set(f"old/{i}", repo.commit("feat: 先放着", repo.first, days=120))
    for i in range(25):
        repo.set(f"worktree-agent-a{i:02d}bc3f9", repo.commit("feat: 干活", repo.tip))
    got = repo.check()
    assert [n["id"] for n in got["notes"]] == ["many", "merged", "cold", "parallel"] and got["verdict"] == "拧成麻花"


def test_the_same_line_all_day_and_every_line_gets_its_turn(repo):
    for i in range(5):
        repo.set(f"done/{i}", repo.first)
    say = lambda d: note(gitcheck.check(repo.root, today=d, now=NOW), "merged")["say"]
    assert say(TODAY) == say(TODAY)
    assert len({say(date(2026, 12, d)) for d in range(1, 31)}) == 3


def test_odd_repositories_do_not_break(tmp_path, repo):
    empty = tmp_path / "empty"; empty.mkdir(); git(empty, "init", "-q")
    assert gitcheck.check(empty, today=TODAY, now=NOW)["verdict"] == "先不点评"
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{repo.root}", str(shallow)], check=True, capture_output=True)
    got = gitcheck.check(shallow, today=TODAY, now=NOW)
    assert got["shallow"] is True and got["notes"] == []
    git(repo.root, "symbolic-ref", "HEAD", "refs/heads/odd"); git(repo.root, "branch", "-m", "main", "odd")
    assert gitcheck.check(repo.root, today=TODAY, now=NOW)["main"] is None


def test_nobody_is_named(repo):
    for i in range(5):
        repo.set(f"done/{i}", repo.first)
    assert "某同事" not in json.dumps(repo.check(), ensure_ascii=False)


def test_scan_carries_it_and_survives_its_failure(repo, monkeypatch, capsys):
    report = repo.root / ".code-analyze" / "report.json"
    assert main(["scan", "--root", str(repo.root)]) == 0
    before = json.loads(report.read_text(encoding="utf-8"))
    assert before["git"]["verdict"] == "清爽" and "分支和提交：清爽" in capsys.readouterr().out
    monkeypatch.setattr(gitcheck, "_measure", lambda *a: 1 / 0)
    assert main(["scan", "--root", str(repo.root)]) == 0
    after = json.loads(report.read_text(encoding="utf-8"))
    assert after["git"]["verdict"] == "没量出来" and after["scores"] == before["scores"]


def test_outside_git_there_is_no_such_section(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    main(["scan", "--root", str(tmp_path)])
    assert json.loads((tmp_path / ".code-analyze" / "report.json").read_text(encoding="utf-8"))["git"] is None


def test_running_out_of_time_is_not_reported_as_clean(repo, monkeypatch):
    monkeypatch.setattr(gitcheck, "TOTAL_S", 0)
    assert repo.check()["verdict"] == "没量出来"
