"""体检要说清楚：扫了哪些，哪些没扫，为什么没扫。"""
import subprocess

from code_analyze.config import Config
from code_analyze.files import list_source_files, survey
from code_analyze.metrics import measure_repo
from code_analyze.report import build_report


def _put(root, rel, text="x = 1\n"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        p.write_bytes(text)
    else:
        p.write_text(text, encoding="utf-8")


def _git(root):
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)


def _skipped(scope):
    return {s["reason"]: s for s in scope["skipped"]}


def test_survey_scans_the_same_files_as_before(tmp_path):
    _put(tmp_path, "a.py")
    _put(tmp_path, "web/b.ts", "export const b = 1\n")
    _put(tmp_path, "run.sh", "echo hi\n")
    files, scope = survey(tmp_path, Config())
    assert [f.path for f in files] == [f.path for f in list_source_files(tmp_path, Config())] == ["a.py", "web/b.ts"]
    assert scope["scanned"] == 2 and scope["seen"] == 3


def test_unsupported_code_is_listed_by_kind(tmp_path):
    _git(tmp_path)
    _put(tmp_path, "a.py")
    for name in ("deploy/run.sh", "deploy/build.sh", "site/index.html", "site/style.css", "Dockerfile"):
        _put(tmp_path, name, "x\n")
    _, scope = survey(tmp_path, Config())
    un = _skipped(scope)["unsupported"]
    assert un["count"] == 5
    assert un["kinds"] == [{"kind": ".sh", "count": 2}, {"kind": ".css", "count": 1}, {"kind": ".html", "count": 1},
                           {"kind": "Dockerfile", "count": 1}]
    assert un["paths"] == ["Dockerfile", "deploy/build.sh", "deploy/run.sh", "site/index.html", "site/style.css"]


def test_non_code_is_only_counted(tmp_path):
    _put(tmp_path, "a.py")
    _put(tmp_path, "logo.png", b"\x89PNG\0\0")
    _put(tmp_path, "README.md", "# hi\n")
    _put(tmp_path, "data.json", "{}\n")
    _, scope = survey(tmp_path, Config())
    assert scope["other"] == 3
    assert scope["skipped"] == []
    assert scope["seen"] == 4


def test_excluded_files_say_which_rule(tmp_path):
    _git(tmp_path)
    _put(tmp_path, "a.js", "const a = 1\n")
    _put(tmp_path, "a.min.js", "const a=1\n")
    _put(tmp_path, "vendor/lib.js", "const l = 1\n")
    _put(tmp_path, "vendor/lib.css", "a{}\n")
    _, scope = survey(tmp_path, Config())
    ex = _skipped(scope)["excluded"]
    assert ex["count"] == 3
    assert ex["kinds"] == [{"kind": "**/vendor/**", "count": 2}, {"kind": "**/*.min.js", "count": 1}]
    assert "unsupported" not in _skipped(scope)        # 被规则挡掉的不再算一次「不支持」


def test_files_that_cannot_be_read_as_code(tmp_path):
    _put(tmp_path, "a.py")
    _put(tmp_path, "big.py", "x = 1\n" * 10)
    _put(tmp_path, "packed.js", "var a=" + "1+" * 3000 + "1\n")
    _put(tmp_path, "blob.py", b"abc\0def\n")
    (tmp_path / "link.py").symlink_to(tmp_path / "a.py")
    cfg = Config(max_file_bytes=40)
    files, scope = survey(tmp_path, cfg)
    assert [f.path for f in files] == ["a.py"]
    got = {r: s["paths"] for r, s in _skipped(scope).items()}
    assert got == {"large": ["big.py", "packed.js"], "binary": ["blob.py"], "link": ["link.py"]}
    _, scope = survey(tmp_path, Config())
    assert _skipped(scope)["minified"]["paths"] == ["packed.js"]


def test_paths_are_capped_but_counts_are_not(tmp_path):
    for i in range(70):
        _put(tmp_path, f"s/{i:03}.sh", "x\n")
    _, scope = survey(tmp_path, Config())
    un = _skipped(scope)["unsupported"]
    assert un["count"] == 70 and len(un["paths"]) == 50


def test_without_git_says_which_folders_were_left_out(tmp_path):
    _put(tmp_path, "a.py")
    _put(tmp_path, "node_modules/x/index.js", "x\n")
    _put(tmp_path, "sub/venv/lib.py")
    _put(tmp_path, ".hidden/h.py")
    _, scope = survey(tmp_path, Config())
    assert scope["dirs"] == ["node_modules", "sub/venv"]
    assert scope["seen"] == 1


def test_with_git_no_folders_are_left_out_wholesale(tmp_path):
    _git(tmp_path)
    _put(tmp_path, "a.py")
    _, scope = survey(tmp_path, Config())
    assert scope["dirs"] == []


def test_own_state_folder_is_not_counted(tmp_path):
    _put(tmp_path, "a.py")
    _put(tmp_path, ".code-analyze/report.json", "{}\n")
    _git(tmp_path)
    _, scope = survey(tmp_path, Config())
    assert scope["seen"] == 1 and scope["other"] == 0


def test_report_carries_scope(tmp_path):
    _put(tmp_path, "a.py")
    _put(tmp_path, "run.sh", "echo\n")
    cfg = Config()
    files, scope = survey(tmp_path, cfg)
    report = build_report(tmp_path, cfg, files, measure_repo(tmp_path, files, cfg), {}, {}, scope)
    assert report["scope"]["scanned"] == report["totals"]["files"] == 1
    assert report["scope"]["skipped"][0]["reason"] == "unsupported"


def test_scan_command_says_what_was_left_out(tmp_path, capsys):
    from code_analyze.cli import main
    _put(tmp_path, "a.py")
    _put(tmp_path, "run.sh", "echo\n")
    _put(tmp_path, "b.sh", "echo\n")
    assert main(["scan", "--root", str(tmp_path), "--state-dir", str(tmp_path / "st")]) == 0
    out = capsys.readouterr().out
    assert "没扫 2 个代码文件（.sh 2 个）" in out
