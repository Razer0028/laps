"""短い指定でセッションを続ける（2026-11-28 オーナー「resume とかも ID 長すぎて入力するの面倒」）と、TUI の敵対レビューの直し。"""
from __future__ import annotations

import json
import os
import time

import pytest

from laps.term import slash


def _sessions(tmp_path, monkeypatch, ids):
    home = tmp_path / "home"
    monkeypatch.setenv("LAPS_HOME", str(home))
    from laps.session import sessions_dir
    root = sessions_dir()
    for n, (sid, text) in enumerate(ids):
        d = root / sid
        d.mkdir(parents=True)
        p = d / "messages.jsonl"
        p.write_text(json.dumps({"role": "user", "content": text}, ensure_ascii=False) + "\n", encoding="utf-8")
        t = time.time() - 1000 + n * 10                        # 後ろほど新しい
        os.utime(p, (t, t))
    return str(home)


IDS = [("20261127_090000_aaaaaa", "古い依頼"), ("20261128_101530_a1b2c3", "昨日の続き"),
       ("20261128_111111_ffee01", "いちばん新しい依頼")]


def test_short_forms_resolve_to_existing_sessions(tmp_path, monkeypatch):
    home = _sessions(tmp_path, monkeypatch, IDS)
    r = slash.resolve_session
    assert r(home, "last") == ("20261128_111111_ffee01", "")
    assert r(home, "1")[0] == "20261128_111111_ffee01", "番号は新しい順"
    assert r(home, "3")[0] == "20261127_090000_aaaaaa"
    assert r(home, "a1b2c3")[0] == "20261128_101530_a1b2c3", "末尾 6 字"
    assert r(home, "20261128_101530_a1b2c3")[0] == "20261128_101530_a1b2c3"
    sid, err = r(home, "20261128")
    assert sid is None and "2 件" in err, "当たりが 2 つなら選ばない"
    sid, err = r(home, "20261128_101530_a1b2c4")
    assert sid is None, "打ち間違いの id で新しい空の会話を始めない"
    assert r(home, "9")[0] is None and r(home, "ab")[0] is None
    shown = ["20261127_090000_aaaaaa", "20261128_111111_ffee01"]
    assert r(home, "1", shown)[0] == "20261127_090000_aaaaaa", "番号は直前に出した一覧で数える"


def test_list_is_numbered_and_resume_sets_the_session(tmp_path, monkeypatch):
    home = _sessions(tmp_path, monkeypatch, IDS)
    from io import StringIO
    from rich.console import Console
    buf = StringIO()

    class Ctx:
        console = Console(file=buf, width=120, force_terminal=False)
        session = None
        client = None
        cfg = {}
    ctx = Ctx()
    monkeypatch.setattr(slash, "_client_home", lambda c: home)
    slash._cmd_resume(ctx, "")
    out = buf.getvalue()
    assert " 1  " in out and "ffee01" in out and "いちばん新しい依頼" in out
    assert ctx._resume_rows[0] == "20261128_111111_ffee01"
    slash._cmd_resume(ctx, "2")
    assert ctx.session == "20261128_101530_a1b2c3"
    assert "最後の依頼: 昨日の続き" in buf.getvalue()


def test_snippet_is_cut_by_cell_width():
    from rich.cells import cell_len
    lines = [json.dumps({"role": "user", "content": "あ" * 100}, ensure_ascii=False)]
    s = slash._scan_user(lines, 60)
    assert cell_len(s) <= 61 and s.endswith("…")


def _app(tmp_path, monkeypatch):
    pytest.importorskip("textual")
    monkeypatch.setenv("HOME", str(tmp_path))
    from laps.term import tui

    class _Client:
        workspace = str(tmp_path)

        def __getattr__(self, k):
            return None

    class _Ctx:
        exit_requested = False
        client = _Client()
        session = None
        events = []

        def __getattr__(self, k):
            return None

    monkeypatch.setattr(tui.Poller, "start", lambda self: None)
    monkeypatch.setattr(tui.BlackwallTui, "_boot", lambda self: None)
    return tui, tui.BlackwallTui(_Ctx(), cfg={}, config_path=None)


def test_small_and_short_terminals(tmp_path, monkeypatch):
    tui, app = _app(tmp_path, monkeypatch)
    import asyncio

    async def main():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.2)
            assert not app.query_one("#top").display, "低い端末では上の箱を畳む"
            await pilot.resize_terminal(40, 12)
            await pilot.pause(0.2)
            assert app.query_one("#small").display and not app.query_one("#mid").display
            await pilot.resize_terminal(120, 40)
            await pilot.pause(0.2)
            assert not app.query_one("#small").display and app.query_one("#mid").display and app.query_one("#top").display
    asyncio.run(main())


def test_bare_resume_opens_the_picker_and_boot_failure_does_not_queue(tmp_path, monkeypatch):
    home = _sessions(tmp_path, monkeypatch, IDS)
    tui, app = _app(tmp_path, monkeypatch)
    monkeypatch.setattr(slash, "_client_home", lambda c: home)
    import asyncio

    async def main():
        async with app.run_test(size=(120, 40)) as pilot:
            app.ready = True
            app._pick_session()
            await pilot.pause(0.3)
            assert isinstance(app.screen, tui.SessionPickModal)
            await pilot.press("escape")
            await pilot.pause(0.2)
            app.boot_failed = True
            app.on_prompt_area_submitted(tui.PromptArea.Submitted(app.query_one("#inp"), "やって"))
            assert not app.queue, "起動に失敗したら待ちの列に積まない"
    asyncio.run(main())
