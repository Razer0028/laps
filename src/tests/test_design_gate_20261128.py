"""画面のファイルを書く前にデザインの決まり（同梱の design スキル）を読ませる門（2026-11-28 オーナー指示・Terminal 経由）。"""
from __future__ import annotations

from types import SimpleNamespace

from laps.engine import aids
from laps.oc import skilltool


def _aids(raw=None):
    counts = []
    a = SimpleNamespace(t=SimpleNamespace(raw=raw or []), _count=lambda k, n=1: counts.append(k))
    x = aids.Aids.__new__(aids.Aids)
    x.a, x.design_read, x.design_blocks = a, False, 0
    x.design_task, x.researched, x.research_blocks = False, False, 0
    return x, counts


def test_screen_files_wait_for_the_design_rules(monkeypatch):
    monkeypatch.delenv("LAPS_DESIGN_GATE", raising=False)
    monkeypatch.setenv("LAPS_DESIGN_RESEARCH", "0")          # 手本の門は別の試験（test_research_comes_before_a_new_screen）
    x, counts = _aids()
    assert x.design_hold("Write", {"file_path": "src/main.py"}) == "", "画面でないファイルは止めない"
    assert x.design_hold("Read", {"file_path": "a.css"}) == ""
    msg = x.design_hold("Write", {"file_path": "web/app.css", "content": ""})
    assert msg.startswith("Not run yet") and "Every screen" in msg and "transition: all" in msg and "Game UIs" in msg, "ハーネスが決まりの本文を渡す"
    assert "name: design" not in msg, "前付けは渡さない"
    assert x.design_hold("Write", {"file_path": "web/app.css", "content": ""}) == "", "渡した後は止めない（止めるのは 1 回だけ）"
    assert "design_gate_blocked" in counts
    y, _ = _aids()
    assert y.design_hold("ApplyPatch", {"patch": "*** Update File: ui/index.html\n"}) != ""


def test_reading_the_skill_opens_it_only_through_tool_results(monkeypatch):
    monkeypatch.delenv("LAPS_DESIGN_GATE", raising=False)
    x, _ = _aids([{"role": "assistant", "content": "I read " + aids.DESIGN_MARK}])
    assert x.design_hold("Edit", {"file_path": "a.tsx"}), "モデルの発言に目印を書いても通さない"
    y, _ = _aids([{"role": "tool", "content": "<skill_content>… " + aids.DESIGN_MARK + " …"}])
    assert y.design_hold("Edit", {"file_path": "a.tsx"}) == ""


def test_switch_and_give_up(monkeypatch):
    monkeypatch.setenv("LAPS_DESIGN_GATE", "0")
    x, _ = _aids()
    assert x.design_hold("Write", {"file_path": "a.html"}) == ""
    monkeypatch.delenv("LAPS_DESIGN_GATE")
    y, counts = _aids()
    monkeypatch.setattr(aids, "_design_rules", lambda: "")      # 本文が読めない時は Skill を読ませる形に戻り、3 回で通す
    for _ in range(3):
        assert 'Skill(name="design")' in y.design_hold("Write", {"file_path": "a.html"})
    assert y.design_hold("Write", {"file_path": "a.html"}) == "" and "design_gate_gave_up" in counts


def test_the_bundled_skill_carries_the_mark():
    body = (skilltool.BUNDLED_DIR / "design" / "SKILL.md").read_text(encoding="utf-8")
    assert aids.DESIGN_MARK in body and "name: design" in body


def test_skill_tool_loads_design_and_the_result_carries_the_mark(tmp_path):
    from laps.engine.tools import misc
    assert "design" in misc.list_skills(str(tmp_path))


def test_screen_searches_put_design_first(tmp_path, monkeypatch):
    from laps.engine.tools import misc
    from laps.oc import skilltool as st
    monkeypatch.setattr(st, "skill_tool", lambda inp: "1. someone/ui@thing — outside result")
    ctx = SimpleNamespace(workspace=str(tmp_path), tokens=0)
    r = misc.skill({"action": "search", "q": "dashboard layout | css theme"}, ctx)
    assert r.output.startswith("Bundled and required for screen work: Skill(name=\"design\")")
    assert aids.DESIGN_MARK not in r.output, "検索の結果だけで読んだことにしない"
    r2 = misc.skill({"action": "search", "q": "postgres backup"}, ctx)
    assert not r2.output.startswith("Bundled")


def _aids_full(raw=None, child=False):
    counts = []
    a = SimpleNamespace(t=SimpleNamespace(raw=raw or []), _count=lambda k, n=1: counts.append(k), child=child)
    x = aids.Aids.__new__(aids.Aids)
    x.a, x.design_read, x.design_blocks = a, False, 0
    x.design_task, x.researched, x.research_blocks = False, False, 0
    return x, counts


def test_more_screen_kinds_are_held(monkeypatch):
    monkeypatch.delenv("LAPS_DESIGN_GATE", raising=False)
    for path in ("ui/menu.tscn", "Assets/UI/main.uxml", "Assets/UI/main.uss", "app.tcss", "Main.qml", "View.xaml",
                 "app/src/main/res/layout/activity_main.xml", "ui/theme_dark.tres"):
        x, _ = _aids_full()
        assert x.design_hold("Write", {"file_path": path}), path
    x, _ = _aids_full()
    assert x.design_hold("Write", {"file_path": "app/src/main/AndroidManifest.xml"}) == ""
    assert x.design_hold("Write", {"file_path": "scenes/data.tres"}) == ""


def test_design_request_hands_the_rules_over_at_the_start(monkeypatch):
    monkeypatch.delenv("LAPS_DESIGN_GATE", raising=False)
    x, counts = _aids_full()
    note = x._design_note("Unreal のメニュー画面のデザインを作って")
    assert note.startswith("[Harness]") and "Game UIs" in note and x.design_task and x.design_read
    assert "design_rules_on_request" in counts
    y, _ = _aids_full()
    assert y._design_note("このバグを直して") == "" and not y.design_task
    z, _ = _aids_full(child=True)
    assert z._design_note("画面のデザインを作って") == "", "サブエージェントには渡さない"
    w, _ = _aids_full([{"role": "user", "bw_note": True, "content": "[Harness] … " + aids.DESIGN_MARK}])
    assert w.design_hold("Write", {"file_path": "a.css"}) == "" or w.research_blocks == 1, "前の依頼で渡した決まりは読んだ扱い"


def test_research_comes_before_a_new_screen(monkeypatch):
    monkeypatch.delenv("LAPS_DESIGN_GATE", raising=False)
    monkeypatch.delenv("LAPS_DESIGN_RESEARCH", raising=False)
    x, counts = _aids_full([{"role": "tool", "content": aids.DESIGN_MARK}])
    msg = x.design_hold("Write", {"file_path": "web/index.html"})
    assert msg.startswith("Not run yet: before building this screen") and "generic words" in msg
    assert x.design_hold("Write", {"file_path": "web/index.html"}) == "", "止めるのは 1 回だけ"
    assert "design_research_skipped" in counts
    y, _ = _aids_full([{"role": "tool", "content": aids.DESIGN_MARK}, {"role": "tool", "name": "WebSearch", "content": "1. …"}])
    assert y.design_hold("Write", {"file_path": "web/index.html"}) == "", "調べた後は止めない"
    z, _ = _aids_full([{"role": "tool", "content": aids.DESIGN_MARK}])
    assert z.design_hold("Edit", {"file_path": "a.css", "old_string": "a", "new_string": "color: var(--x);"}) == "", \
        "既にある画面の小さな直しでは止めない"
    monkeypatch.setenv("LAPS_DESIGN_RESEARCH", "0")
    q, _ = _aids_full([{"role": "tool", "content": aids.DESIGN_MARK}])
    assert q.design_hold("Write", {"file_path": "web/index.html"}) == ""
