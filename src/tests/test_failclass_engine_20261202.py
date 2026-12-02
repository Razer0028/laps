"""★2026-12-02 新しい中核の道具の文を分類する（記録 11-22〜12-02 で fail:Edit:other 21・ApplyPatch 20・WebFetch 15 が「その他」だった）。
文は記録に出た頭の形（パスと URL は作り物）。"""
import pytest

from laps.oc import failclass as fc

CASES = [
    ("Edit", "error", "Error: old_string was not found in the file. No similar line in the file", "not_found"),
    ("Edit", "error", "Error: Edit 2 of 3 failed, so nothing was changed. old_string was not found in the file.", "not_found"),
    ("Edit", "error", "Error: Found several matches for old_string. Give more surrounding lines", "multiple"),
    ("Edit", "error", "Error: old_string cannot be empty when editing an existing file.", "empty_old"),
    ("Edit", "error", "Error: /w/a.py changed on disk after you last read or wrote it (a command", "changed_on_disk"),
    ("ApplyPatch", "error", "Error: Patch not applied (nothing was changed): Failed to find these lines in /w/a.py", "patch_context_not_found"),
    ("ApplyPatch", "error", "Error: Patch not applied: a.py already exists. Use '*** Update File:' to change it.", "patch_not_applied"),
    ("Write", "error", "Error: /w/b.txt already exists. Read it first, then Write again", "exists_not_read"),
    ("Write", "error", "Error: [Harness] Not run. The user corrected this kind of action before (2026-11-20)", "correction_gate"),
    ("WebFetch", "error", "Error: HTTP 403 from https://example.com/x", "http_403"),
    ("WebFetch", "error", "Error: could not fetch https://example.com: timed out", "fetch_failed"),
    ("Skill", "error", "Error: no SKILL.md found for a/b (looked in skills/", "skill_not_found"),
    ("Tools", "error", "Error: no window matches 'x'. Open windows:", "no_window"),
    ("Tools", "error", "Error: No tool named 'Foo'. Available: Desktop", "unknown_tool"),
    ("Bash", "denied", "Error: Not run in Ask mode: コマンド置換は解析できないため不可（fail-closed）", "denied_ask_subst"),
    ("Bash", "denied", "Error: Not run in Ask mode: 解析できないため不可（fail-closed）: No closing quotation", "denied_ask_unparsed"),
    ("Bash", "error", "Error: Not run in Ask mode: 解析できないため不可（fail-closed）: No closing quotation", "mode_denied_ask_unparsed"),
    ("Bash", "denied", "Error: This destructive command was not run", "denied"),
]


@pytest.mark.parametrize("name,kind,text,want", CASES)
def test_engine_wording_is_classified(name, kind, text, want):
    assert fc.classify(name, False, kind, text) == want
