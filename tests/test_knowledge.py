from __future__ import annotations

from code_analyze.knowledge import checklist_version, load_checklist


def test_checklist_shape():
    items = load_checklist()
    ids = [i.id for i in items]
    assert len(ids) == 19 == len(set(ids))
    assert [sum(i.id[0] == p for i in items) for p in "IGA"] == [4, 8, 7]
    for i in items:
        assert i.layer == {"I": "impl", "G": "guard", "A": "alert"}[i.id[0]]
        assert i.case and i.look_for and i.not_a_problem
    assert {i.id for i in items if i.system_level} == {"A2", "A6", "A7"}


def test_version_changes_with_content():
    items = load_checklist()
    assert checklist_version(items) == checklist_version(load_checklist())
    assert checklist_version(items[:-1]) != checklist_version(items)
