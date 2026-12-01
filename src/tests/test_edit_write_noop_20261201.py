"""★2026-12-01 Edit と Write の空振り（走行の記録 11-17〜12-01: Edit の identical 6 件・Write の「already exists. Read it first」5 件）。

- Edit: old と new が同じで、その文が（前の項目を当てた後の）ファイルに在れば失敗にせず飛ばし、残りの項目を当てる
  （旧い中核の 10-19 の扱い・10-30 の作り直しで抜けた）。全部が同じなら書かずに ok（empty）。在らなければ今までどおり断る。
- Write: 同じ会話の前の依頼で全文を書いたファイルは、次の依頼で Read し直さなくても書き直せる。
  その後に変わっていれば断る。部分しか知らないファイル（Read だけ・人のファイルへの Edit）は今までどおり Read から。
"""
from __future__ import annotations

import json
import os
import threading

from laps.engine.tools import Ctx, files, patch, shell


def _ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("LAPS_POLICY", "trusted")
    root = tmp_path / "convo"
    root.mkdir(exist_ok=True)
    ws = tmp_path / "ws"
    ws.mkdir(exist_ok=True)
    return Ctx(workspace=str(ws), root=root, cancel=threading.Event(), preempt=threading.Event(), jobs=shell.Jobs())


def _next_request(ctx_prev, tmp_path, monkeypatch):
    """依頼の終わりに残し、次の依頼の Ctx を新しく作って読む（server._run と同じ順）。"""
    files.save_seen(ctx_prev)
    ctx = _ctx(tmp_path, monkeypatch)
    files.load_seen(ctx)
    return ctx


# ── Edit ──

def test_edits_identical_item_is_skipped_and_others_apply(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    p = tmp_path / "ws" / "a.py"
    p.write_text("x = 1\ny = 2\nz = 3\n", encoding="utf-8")
    r = files.edit({"file_path": str(p), "edits": [
        {"old_string": "x = 1", "new_string": "x = 10"},
        {"old_string": "y = 2", "new_string": "y = 2"},
        {"old_string": "z = 3", "new_string": "z = 30"}]}, ctx)
    assert r.ok, r.output
    assert p.read_text(encoding="utf-8") == "x = 10\ny = 2\nz = 30\n"
    assert "edit 2: old_string and new_string are identical" in r.output and "(line 2)" in r.output


def test_edit_single_identical_present_is_empty_not_error(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    p = tmp_path / "ws" / "FINDINGS.md"
    p.write_text("# 事実\n\n## 行き止まり\n- a\n", encoding="utf-8")
    before = os.stat(p).st_mtime_ns
    r = files.edit({"file_path": str(p), "old_string": "## 行き止まり", "new_string": "## 行き止まり"}, ctx)
    assert r.ok and r.kind == "empty", r.output
    assert "No change was needed" in r.output and "(line 3)" in r.output and "new_string" in r.output
    assert os.stat(p).st_mtime_ns == before          # 書いていない
    assert str(p) not in ctx.written


def test_edit_identical_missing_text_still_fails(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    p = tmp_path / "ws" / "a.py"
    p.write_text("x = 1\n", encoding="utf-8")
    r = files.edit({"file_path": str(p), "edits": [
        {"old_string": "x = 1", "new_string": "x = 2"},
        {"old_string": "q = 9", "new_string": "q = 9"}]}, ctx)
    assert not r.ok
    assert p.read_text(encoding="utf-8") == "x = 1\n"     # まとめは全部か無しか


def test_edit_identical_judged_after_earlier_items(tmp_path, monkeypatch):
    """前の項目で消えた文を、後の項目が「同じ」で指していたら在らない＝断る（元の中身では判定しない）。"""
    ctx = _ctx(tmp_path, monkeypatch)
    p = tmp_path / "ws" / "a.py"
    p.write_text("a = 1\nb = 2\n", encoding="utf-8")
    r = files.edit({"file_path": str(p), "edits": [
        {"old_string": "b = 2", "new_string": "b = 3"},
        {"old_string": "b = 2", "new_string": "b = 2"}]}, ctx)
    assert not r.ok
    assert p.read_text(encoding="utf-8") == "a = 1\nb = 2\n"


# ── Write（依頼をまたぐ） ──

def test_write_rewrites_own_file_from_earlier_request(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    p = tmp_path / "ws" / "_scratch" / "probe.py"
    assert files.write({"file_path": str(p), "content": "print(1)\n"}, ctx).ok
    ctx = _next_request(ctx, tmp_path, monkeypatch)
    r = files.write({"file_path": str(p), "content": "print(2)\n"}, ctx)
    assert r.ok, r.output
    assert p.read_text(encoding="utf-8") == "print(2)\n"
    assert list((tmp_path / "convo" / "file-history").iterdir())      # 前の中身は控えてある


def test_write_refuses_when_changed_after_earlier_request(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    p = tmp_path / "ws" / "probe.py"
    assert files.write({"file_path": str(p), "content": "print(1)\n"}, ctx).ok
    ctx = _next_request(ctx, tmp_path, monkeypatch)
    p.write_text("print('someone else')\n", encoding="utf-8")
    st = os.stat(p)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
    r = files.write({"file_path": str(p), "content": "print(2)\n"}, ctx)
    assert not r.ok and "earlier request" in r.output
    assert p.read_text(encoding="utf-8") == "print('someone else')\n"


def test_write_still_needs_read_for_file_only_read_before(tmp_path, monkeypatch):
    """前の依頼で読んだだけ（部分読みもある）のファイルは残さない＝次の依頼では Read から。"""
    ctx = _ctx(tmp_path, monkeypatch)
    p = tmp_path / "ws" / "user.txt"
    p.write_text("line\n" * 50, encoding="utf-8")
    assert files.read({"file_path": str(p), "offset": 1, "limit": 3}, ctx).ok
    ctx = _next_request(ctx, tmp_path, monkeypatch)
    r = files.write({"file_path": str(p), "content": "new\n"}, ctx)
    assert not r.ok and "Read it first" in r.output


def test_write_still_needs_read_after_editing_someone_elses_file(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    p = tmp_path / "ws" / "user.py"
    p.write_text("a = 1\nb = 2\n", encoding="utf-8")
    assert files.edit({"file_path": str(p), "old_string": "a = 1", "new_string": "a = 5"}, ctx).ok
    ctx = _next_request(ctx, tmp_path, monkeypatch)
    r = files.write({"file_path": str(p), "content": "x\n"}, ctx)
    assert not r.ok and "Read it first" in r.output


def test_own_file_edited_later_stays_known(tmp_path, monkeypatch):
    """全文を書いた後に自分で Edit した物は、指紋を新しくする（次の依頼で「変わった」と断らない）。大きさが変わる直しで確かめる。"""
    ctx = _ctx(tmp_path, monkeypatch)
    p = tmp_path / "ws" / "gen.py"
    assert files.write({"file_path": str(p), "content": "a = 1\n"}, ctx).ok
    ctx = _next_request(ctx, tmp_path, monkeypatch)
    assert files.edit({"file_path": str(p), "old_string": "a = 1", "new_string": "a = 22"}, ctx).ok
    ctx = _next_request(ctx, tmp_path, monkeypatch)
    r = files.write({"file_path": str(p), "content": "a = 3\n"}, ctx)
    assert r.ok, r.output


def test_own_file_changed_by_someone_then_edited_is_forgotten(tmp_path, monkeypatch):
    """前の依頼で全文を書いた後に人が変え、この依頼で（全文を読まずに）自分が Edit した物は覚えから外す＝次の依頼の Write は Read から。"""
    ctx = _ctx(tmp_path, monkeypatch)
    p = tmp_path / "ws" / "gen.py"
    assert files.write({"file_path": str(p), "content": "a = 1\n"}, ctx).ok
    ctx = _next_request(ctx, tmp_path, monkeypatch)
    p.write_text("a = 1\nb = 'by someone'\n", encoding="utf-8")
    assert files.edit({"file_path": str(p), "old_string": "a = 1", "new_string": "a = 22"}, ctx).ok
    ctx = _next_request(ctx, tmp_path, monkeypatch)
    r = files.write({"file_path": str(p), "content": "a = 3\n"}, ctx)
    assert not r.ok
    assert "b = 'by someone'" in p.read_text(encoding="utf-8")


def test_patch_update_own_file_stays_known(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    p = tmp_path / "ws" / "gen.py"
    assert files.write({"file_path": str(p), "content": "a = 1\nb = 2\n"}, ctx).ok
    ctx = _next_request(ctx, tmp_path, monkeypatch)
    r = patch.run({"patch": "*** Begin Patch\n*** Update File: gen.py\n@@\n-a = 1\n+a = 100\n b = 2\n*** End Patch\n"}, ctx)
    assert r.ok, r.output
    ctx = _next_request(ctx, tmp_path, monkeypatch)
    assert files.write({"file_path": str(p), "content": "c = 3\n"}, ctx).ok


def test_patch_add_file_is_known_next_request(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    r = patch.run({"patch": "*** Begin Patch\n*** Add File: new.py\n+print(1)\n*** End Patch\n"}, ctx)
    assert r.ok, r.output
    ctx = _next_request(ctx, tmp_path, monkeypatch)
    r = files.write({"file_path": str(tmp_path / "ws" / "new.py"), "content": "print(2)\n"}, ctx)
    assert r.ok, r.output


def test_seen_file_broken_or_missing_is_empty(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    (tmp_path / "convo" / files.SEEN_FILE).write_text("{broken", encoding="utf-8")
    files.load_seen(ctx)
    assert ctx.prior == {}
    (tmp_path / "convo" / files.SEEN_FILE).write_text(json.dumps({"a": [1, 2], "b": "x", "c": [1]}), encoding="utf-8")
    files.load_seen(ctx)
    assert ctx.prior == {"a": (1, 2)}


def test_seen_file_keeps_newest(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "SEEN_MAX", 3)
    ctx = _ctx(tmp_path, monkeypatch)
    for k in range(5):
        assert files.write({"file_path": str(tmp_path / "ws" / f"f{k}.py"), "content": f"{k}\n"}, ctx).ok
    files.save_seen(ctx)
    kept = json.loads((tmp_path / "convo" / files.SEEN_FILE).read_text(encoding="utf-8"))
    assert [os.path.basename(p) for p in kept] == ["f2.py", "f3.py", "f4.py"]
