from __future__ import annotations

import pytest

from code_analyze.knowledge import load_checklist
from code_analyze.skillgen import MARKER, install_skill, render_skill

from test_cli import run_cli


def test_skill_content():
    s = render_skill(load_checklist())
    assert s.startswith("---\nname: design-gap-check\n") and MARKER in s
    assert all(i.id in s and i.name in s for i in load_checklist())
    assert "| 环节 | 会出什么错 | 防护做法 | 告警做法 | 不做的理由 |" in s and "不涉及防护和告警" in s
    front = s.split("---\n")[1]
    assert "description:" in front and "方案" in front and "设计文档" in front
    assert "推给谁" in s and "什么情况推" in s and "多久推一次" in s
    assert all(layer in s for layer in ("实现层", "防护层", "告警层"))


def test_wont_overwrite_foreign_file(tmp_path):
    p = tmp_path / "design-gap-check" / "SKILL.md"
    p.parent.mkdir()
    p.write_text("我自己写的")
    with pytest.raises(FileExistsError):
        install_skill(tmp_path, load_checklist())
    assert p.read_text() == "我自己写的"
    assert install_skill(tmp_path, load_checklist(), force=True).read_text() != "我自己写的"


def test_regenerate_overwrites_own_file(tmp_path):
    first = install_skill(tmp_path, load_checklist())
    assert first == tmp_path / "design-gap-check" / "SKILL.md"
    install_skill(tmp_path, load_checklist()[:5])
    assert "A7" not in first.read_text() and "I1" in first.read_text()


def test_cli_installs_for_the_user_by_default_and_for_the_project_on_request(tmp_path):
    home, root = tmp_path / "home", tmp_path / "proj"
    home.mkdir()
    root.mkdir()
    r = run_cli("install-skill", root=root, state=tmp_path / "s", env={"HOME": str(home)})
    assert r.code == 0 and (home / ".claude" / "skills" / "design-gap-check" / "SKILL.md").is_file()
    assert not (root / ".claude").exists() and "design-gap-check" in r.stdout
    assert run_cli("install-skill", "--project", root=root, state=tmp_path / "s", env={"HOME": str(home)}).code == 0
    assert (root / ".claude" / "skills" / "design-gap-check" / "SKILL.md").is_file()


def test_cli_refuses_to_overwrite_a_foreign_skill(tmp_path):
    home = tmp_path / "home"
    mine = home / ".claude" / "skills" / "design-gap-check" / "SKILL.md"
    mine.parent.mkdir(parents=True)
    mine.write_text("我自己写的")
    r = run_cli("install-skill", root=tmp_path, state=tmp_path / "s", env={"HOME": str(home)})
    assert r.code == 2 and "--force" in r.stderr and mine.read_text() == "我自己写的"
    assert run_cli("install-skill", "--force", root=tmp_path, state=tmp_path / "s", env={"HOME": str(home)}).code == 0


def test_description_also_covers_changes_that_need_no_table():
    # 触发说明里要讲到「小改动也过一眼」，不然只改文字的活根本不会加载这个技能，那一句「不涉及」就没人写
    from code_analyze.knowledge import load_checklist
    from code_analyze.skillgen import render_skill

    head = render_skill(load_checklist()).split("---")[1]
    assert "写方案" in head and "不涉及防护和告警" in head
