"""★2026-12-01 ApplyPatch の当て方（走行の記録で ApplyPatch の失敗が 41/211＝19%）。

- `@@ <目印>` の目印の行が、塊の最初の文脈の行と同じ形（Codex 以外のモデルがよく書く）でも当たる。
- 塊の順番が前後した（後ろの塊が前の塊より上を変える）ときは、ファイル全体で一致が 1 か所だけなら当て、どこに当てたかを添える。
- 一致が 2 か所以上なら当てない（違う所を黙って変えない）。
- 外れたときの「近い行」は、実際に外れた塊について出す。
"""
from __future__ import annotations

import threading

from laps.engine.tools import Ctx, patch, shell


def _ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("LAPS_POLICY", "trusted")
    return Ctx(workspace=str(tmp_path), root=tmp_path, cancel=threading.Event(), preempt=threading.Event(), jobs=shell.Jobs())


def test_anchor_same_as_first_context_line(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    (tmp_path / "main.gd").write_text("extends Node\n\nfunc _expr():\n\tvar x := 1\n\treturn x\n")
    p = ("*** Begin Patch\n*** Update File: main.gd\n@@ func _expr():\n func _expr():\n-\tvar x := 1\n+\tvar x := 2\n"
         "*** End Patch\n")
    r = patch.run({"patch": p}, ctx)
    assert r.ok, r.output
    assert (tmp_path / "main.gd").read_text() == "extends Node\n\nfunc _expr():\n\tvar x := 2\n\treturn x\n"
    assert "Note:" not in r.output


def test_blocks_out_of_order_apply_when_unique(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    (tmp_path / "a.py").write_text("def one():\n    return 1\n\n\ndef two():\n    return 2\n")
    p = ("*** Begin Patch\n*** Update File: a.py\n@@ def two():\n-    return 2\n+    return 22\n"
         "@@ def one():\n-    return 1\n+    return 11\n*** End Patch\n")
    r = patch.run({"patch": p}, ctx)
    assert r.ok, r.output
    assert (tmp_path / "a.py").read_text() == "def one():\n    return 11\n\n\ndef two():\n    return 22\n"


def test_out_of_order_block_says_where(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    (tmp_path / "b.py").write_text("alpha = 1\nbeta = 2\ngamma = 3\n")
    p = ("*** Begin Patch\n*** Update File: b.py\n-gamma = 3\n+gamma = 33\n@@\n-alpha = 1\n+alpha = 11\n*** End Patch\n")
    r = patch.run({"patch": p}, ctx)
    assert r.ok, r.output
    assert (tmp_path / "b.py").read_text() == "alpha = 11\nbeta = 2\ngamma = 33\n"
    assert "Note:" in r.output and "line 1" in r.output


def test_ambiguous_block_is_not_applied(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    body = "x = 1\ny = 0\nx = 1\nz = 9\n"
    (tmp_path / "c.py").write_text(body)
    # z の後ろには x = 1 が無く、前には 2 か所ある → 当てない
    p = ("*** Begin Patch\n*** Update File: c.py\n-z = 9\n+z = 99\n@@\n-x = 1\n+x = 2\n*** End Patch\n")
    r = patch.run({"patch": p}, ctx)
    assert not r.ok and "nothing was changed" in r.output
    assert (tmp_path / "c.py").read_text() == body


def test_hint_is_for_the_block_that_failed(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    filler = "".join(f"pad_{i} = {i}\n" for i in range(40))   # 2 つの塊を離す（近い行の窓に両方が入らないように）
    (tmp_path / "d.py").write_text("first = 1\nsecond = 2\n" + filler + "third_value = 3\n")
    p = ("*** Begin Patch\n*** Update File: d.py\n-first = 1\n+first = 10\n@@\n-third_valeu = 3\n+third_value = 30\n"
         "*** End Patch\n")
    r = patch.run({"patch": p}, ctx)
    assert not r.ok
    assert "third_valeu" in r.output.split("The closest text")[0]
    hint = r.output.split("The closest text", 1)[1]
    assert "third_value = 3" in hint and "first = 1" not in hint   # 近い行は外れた塊（third_…）について出す


def test_anchor_above_previous_block(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    (tmp_path / "e.py").write_text("def setup():\n    a = 1\n\n\ndef run():\n    b = 2\n")
    p = ("*** Begin Patch\n*** Update File: e.py\n@@ def run():\n-    b = 2\n+    b = 20\n"
         "@@ def setup():\n-    a = 1\n+    a = 10\n*** End Patch\n")
    r = patch.run({"patch": p}, ctx)
    assert r.ok, r.output
    assert (tmp_path / "e.py").read_text() == "def setup():\n    a = 10\n\n\ndef run():\n    b = 20\n"


def test_thin_block_is_not_searched_from_the_top(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    body = "def f():\n    pass\n}\nz = 1\n"
    (tmp_path / "g.py").write_text(body)
    # 後ろの塊は「}」1 行だけ＝中身が薄い。前の塊（z = 1）より上にしか無いが、頭から探して当てはしない
    p = "*** Begin Patch\n*** Update File: g.py\n-z = 1\n+z = 2\n@@\n-}\n+};\n*** End Patch\n"
    r = patch.run({"patch": p}, ctx)
    assert not r.ok and (tmp_path / "g.py").read_text() == body
