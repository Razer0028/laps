"""筋書き試験（tests/scenarios/*.md と 1 対 1）。偽の推論機で走行のループ全体を回す（2026-12-02）。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from tests.test_engine_20261030 import Fake, Rec, env  # noqa: F401  （env は pytest の器）

HERE = Path(__file__).resolve().parent / "scenarios"


def test_every_scenario_has_a_test():
    names = {m.group(1).lower() for p in HERE.glob("SC*.md") if (m := re.match(r"(SC\d+)", p.name))}
    tests = {m.group(1) for n in globals() if (m := re.match(r"test_(sc\d+)_", n))}
    assert names and names == tests, (names, tests)


def test_sc01_edit_not_found_is_counted(env):
    a, fake, rec, ws = env([{"calls": [("Edit", {"file_path": "a.py", "old_string": "y = 2", "new_string": "y = 3"})]},
                            {"calls": [("Edit", {"file_path": "a.py", "edits": [
                                {"old_string": "x = 1", "new_string": "x = 2"}, {"old_string": "z = 9", "new_string": "z = 0"}]})]},
                            {"text": "直せませんでした。"}])
    (ws / "a.py").write_text("x = 1\n")
    from laps.engine.aids import Aids
    from laps.engine.finish import Finish
    a.aids = Aids(a)
    a.finish = Finish(a, a.aids)
    a.run("a.py を直して")
    assert (ws / "a.py").read_text() == "x = 1\n"
    assert a.counters.get("fail:Edit:not_found") == 2, {k: v for k, v in a.counters.items() if k.startswith("fail:")}
    assert not a.counters.get("fail:Edit:other")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX のシェルで試す")
def test_sc02_ask_unparsed_is_counted_and_explained(env, monkeypatch):
    a, fake, rec, ws = env([{"calls": [("Bash", {"command": "cat $(ls *.txt) > out.txt"})]}, {"text": "読めませんでした。"}])
    monkeypatch.chdir(ws)
    (ws / "a.txt").write_text("hello\n")
    a.ctx.answer_only = True
    from laps.engine.aids import Aids
    from laps.engine.finish import Finish
    a.aids = Aids(a)
    a.finish = Finish(a, a.aids)
    a.run("a.txt には何が書いてある？")
    assert not (ws / "out.txt").exists()
    sent = [m for m in fake.bodies[1]["messages"] if m["role"] == "tool"]
    assert sent and "Not run in Ask mode" in sent[-1]["content"] and "Instead:" in sent[-1]["content"]
    assert a.counters.get("fail:Bash:denied_ask_subst") == 1, {k: v for k, v in a.counters.items() if k.startswith("fail:")}


def test_sc03_reread_diff_names_where_the_request_changed(env):
    from laps.engine import loop
    a, fake, rec, ws = env([{"calls": [("Read", {"file_path": "a.txt"})], "timings": {"prompt_n": 25000, "cache_n": 0}},
                            {"text": "読みました。", "timings": {"prompt_n": 30000, "cache_n": 0}}])
    (ws / "a.txt").write_text("hello\n")
    a.run("a.txt を読んで")
    assert a.counters.get("reread_diff:unknown") == 1          # 1 回目は比べる前が無い
    assert a.counters.get("reread_diff:none") == 1, {k: v for k, v in a.counters.items() if k.startswith("reread")}
    sh = lambda msgs, tools=(), img=None: {"tools": tools, "msgs": msgs, "img": img or [False] * len(msgs)}  # noqa: E731
    assert loop.reread_diff(sh(["s", "u"]), sh(["s2", "u"])) == "system"
    assert loop.reread_diff(sh(["s", "u"]), sh(["s", "u", "a"])) == "none"
    assert loop.reread_diff(sh(["s", "u"], tools="t1"), sh(["s", "u"], tools="t2")) == "tools"
    assert loop.reread_diff(sh(["s", "u", "a"], img=[False, True, False]), sh(["s", "x", "a"])) == "image"
    assert loop.reread_diff(sh(["s", "u", "a"]), sh(["s", "x", "a"])) == "edited"
    assert loop.reread_diff(None, sh(["s"])) == "unknown"


class _Ctl:
    """偽のモデルの切り替え口（GET /v1/models だけ）。"""

    def __init__(self, answer: dict):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        ans = answer

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                b = json.dumps(ans).encode()
                self.send_response(200 if self.path == "/v1/models" else 404)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


def _closed_port() -> int:
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    n = s.getsockname()[1]
    s.close()
    return n


def test_sc04_stopped_backend_is_reported_without_waiting(tmp_path, monkeypatch):
    import threading
    import time

    from laps.engine.llm import LLM, STOPPED_MESSAGE
    from laps.engine.loop import Agent
    from laps.engine.session import Transcript
    from laps.engine.tools import Ctx, base_tools, shell
    monkeypatch.setenv("LAPS_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LAPS_RECONNECT_SECS", "60")
    ctl = _Ctl({"active": None, "units": [{"id": "m", "active": False}], "switch": {"state": "idle"}})
    monkeypatch.setenv("LAPS_MODELCTL_URL", ctl.url)
    t = Transcript()
    ctx = Ctx(workspace=str(tmp_path), root=t.root, cancel=threading.Event(), preempt=threading.Event(), jobs=shell.Jobs())
    rec = Rec()
    a = Agent(llm=LLM(f"http://127.0.0.1:{_closed_port()}/v1", "m"), out=rec, rid="r1", transcript=t, ctx=ctx,
              tools=base_tools("focused"), system="SYSTEM")
    t0 = time.monotonic()
    a.run("こんにちは")
    took = time.monotonic() - t0
    errs = [f.get("message") or "" for k, f in rec.events if k == "error"]
    assert took < 10, took
    assert errs and STOPPED_MESSAGE in errs[-1], errs
    ctl.srv.shutdown()
    # 入れ替え中・聞けない
    llm = LLM(f"http://127.0.0.1:{_closed_port()}/v1", "m")
    ctl2 = _Ctl({"active": None, "units": [], "switch": {"state": "running"}})
    monkeypatch.setenv("LAPS_MODELCTL_URL", ctl2.url)
    assert llm.server_state() == "switching"
    ctl2.srv.shutdown()
    monkeypatch.setenv("LAPS_MODELCTL_URL", f"http://127.0.0.1:{_closed_port()}")
    assert llm.server_state() == ""
    monkeypatch.setenv("LAPS_BACKEND_PROBE", "0")
    assert llm.server_state() == ""


def test_sc05_interrupted_run_is_told_once(tmp_path, monkeypatch):
    import io
    import json
    import time

    from laps.engine import server
    from laps.engine.session import Transcript
    from laps.engine.wire import Out
    monkeypatch.setenv("LAPS_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("LAPS_POLICY", "trusted")
    monkeypatch.setenv("LAPS_EXPLORE_FIRST", "0")
    ws = tmp_path / "ws"
    ws.mkdir()
    t = Transcript()
    t.append({"role": "user", "content": "ビルドして"})
    t.append({"role": "assistant", "content": "", "tool_calls": [
        {"id": "c1", "type": "function", "function": {"name": "Bash", "arguments": json.dumps({"command": "make"})}}]})
    t.write_meta(started=time.time() - 100)              # 終わりの印が無い＝途中で消えた
    sid = t.id
    t.close()
    fake = Fake([{"text": "状態を確かめます。"}, {"text": "はい。"}])
    buf = io.StringIO()
    srv = server.Server(Out(buf))
    srv._run(server.Spec(id="r2", prompt="続けて", session=sid, workspace=str(ws), model="north-test", backend=fake.url))
    sent = json.dumps(fake.bodies[0]["messages"], ensure_ascii=False)
    assert "stopped unexpectedly" in sent
    tool = [m for m in fake.bodies[0]["messages"] if m.get("role") == "tool"]
    assert tool and tool[0]["content"].startswith("Error: Result unknown")
    kinds = [json.loads(l).get("kind") for l in buf.getvalue().splitlines() if l.strip().startswith("{")]
    assert kinds.count("run_interrupted") == 1, kinds
    assert Transcript(sid).read_meta().get("ended")
    buf2 = io.StringIO()
    srv2 = server.Server(Out(buf2))
    srv2._run(server.Spec(id="r3", prompt="ありがとう", session=sid, workspace=str(ws), model="north-test", backend=fake.url))
    assert "run_interrupted" not in buf2.getvalue()
    assert json.dumps(fake.bodies[1]["messages"], ensure_ascii=False).count("stopped unexpectedly") == 1   # 前の依頼に残った 1 つだけ
    fake.close()
    now = time.time()
    assert server.interrupted({"started": now - 10, "ended": now - 50}) == now - 10
    assert server.interrupted({"started": now - 10, "ended": now - 5}) == 0
    assert server.interrupted({"started": now - 40 * 86400}) == 0       # 古い会話の印の欠けは言わない
    t3 = Transcript()
    t3.append({"role": "user", "content": "x"})
    t3.write_meta(started=now - 100)
    t3.close()
    monkeypatch.setenv("LAPS_RUN_RESUME", "0")
    fake3 = Fake([{"text": "はい。"}])
    buf3 = io.StringIO()
    server.Server(Out(buf3))._run(server.Spec(id="r4", prompt="続けて", session=t3.id, workspace=str(ws), model="north-test",
                                              backend=fake3.url))
    assert "run_interrupted" not in buf3.getvalue()
    fake3.close()
    assert server.interrupted({}) == 0
