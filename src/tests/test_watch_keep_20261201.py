"""★2026-12-01 夜 監視を頼まれたのに走行が終わる（オーナー「ClaudeAPI で使うと監視してといってもタスク終了してしまう」）。

記録（21:35〜21:48・Claude API）: モデルは見張りを `nohup bash -c 'while …; sleep …; done' > watch.log &` で切り離して起こし、
「監視は 5 分おきに続けます」と書いて手番を終えた。追っている仕事が 0 なので走行は閉じ、watch.log は誰も読まない。

- 「監視を続けます」と書いて終えようとしたのに待てる仕事が無い → 1 回だけ止めて、run_in_background で起こすか止めたと言うよう伝える。
  割り込み（途中の問い）の後でも効く。待てる仕事があれば言わない。LAPS_WATCH_PROMISE=0 で切る。
- 監視の繰り返しを nohup/& で切り離したら、その場で 1 回だけ伝える（ループの無い nohup・切り離さないループには言わない）。
- 走行を閉じずに待つ間、監視の形の仕事が新しい行を出したらモデルを起こして一言報告させ、また待つ（LAPS_PARK_REPORT_SEC）。
"""
from __future__ import annotations

import sys
import threading
import time

import json

import pytest

from laps.engine import loop
from laps.engine.tools import Ctx, shell
from tests.test_engine_aids_20261030 import run, sent  # noqa: F401  (pytest の fixture を使う)

NOTE = "You wrote that you will keep monitoring, but nothing is running"


def json_dump(body) -> str:
    return json.dumps(body.get("messages"), ensure_ascii=False)


def test_promise_without_a_job_is_stopped_once(run):  # noqa: F811
    go, ws, _ = run
    script = [{"calls": [("Glob", {"pattern": "*.nope"})]},
              {"text": "監視は 5 分おきに続けます（_scratch/watch.log）。"},
              {"text": "監視はここで止めました。続けるには「監視して」と送ってください。"}]
    text, a, fake, _ = go(script, "ログを監視して")
    assert a.counters.get("watch_promise_nudge") == 1
    assert any(NOTE in json_dump(b) and "run_in_background=true" in json_dump(b) for b in fake.bodies)


def test_said_again_after_the_nudge_is_accepted(run):  # noqa: F811
    go, ws, _ = run
    script = [{"calls": [("Glob", {"pattern": "*.nope"})]},
              {"text": "監視を続けます。"},
              {"text": "監視を続けます。"}]
    text, a, fake, _ = go(script, "監視して")
    assert a.counters.get("watch_promise_nudge") == 1                               # 1 回だけ（押し問答にしない）
    assert json_dump(fake.bodies[-1]).count(NOTE) == 1                              # 2 度目の「続けます」の後に言い直していない


def test_plain_reports_are_not_stopped(run, monkeypatch):  # noqa: F811
    go, ws, mp = run
    script = [{"calls": [("Glob", {"pattern": "*.nope"})]}, {"text": "完了予定は 22:30 です。テストは通りました。"}]
    _, a, fake, _ = go(script, "調べて")
    assert not a.counters.get("watch_promise_nudge")
    mp.setenv("LAPS_WATCH_PROMISE", "0")
    script = [{"calls": [("Glob", {"pattern": "*.nope"})]}, {"text": "監視は 5 分おきに続けます。"}]
    _, a, fake, _ = go(script, "監視して")
    assert not a.counters.get("watch_promise_nudge")


def _ctx():
    return Ctx(workspace=".", root=".", cancel=threading.Event(), preempt=threading.Event(), jobs=shell.Jobs())


def test_detached_monitoring_loop_gets_a_hint_once():
    ctx = _ctx()
    cmd = "nohup bash -c 'while true; do tail -1 feed.log; sleep 300; done' > _scratch/watch.log 2>&1 &"
    assert "detached from L.A.P.S" in shell.detach_hint(cmd, ctx)
    assert shell.detach_hint(cmd, ctx) == ""                                  # 1 回だけ
    ctx2 = _ctx()
    assert shell.detach_hint("nohup python train.py > train.log 2>&1 &", ctx2) == ""          # 繰り返しではない
    assert shell.detach_hint("while true; do date; sleep 60; done", ctx2) == ""              # 切り離していない（追える）
    assert "detached" in shell.detach_hint("setsid sh -c 'until grep -q DONE log; do sleep 30; done' &", ctx2)


@pytest.mark.skipif(sys.platform == "win32", reason="Linux の sh")
def test_watcher_output_wakes_with_new_lines(tmp_path, monkeypatch):
    monkeypatch.setenv("LAPS_PARK_REPORT_SEC", "3")
    jobs = shell.Jobs()
    try:
        w = jobs.start("n=0; while true; do n=$((n+1)); echo tick $n; sleep 1; done", str(tmp_path))
        w.background = True
        busy = jobs.start("python3 -c \"import time\nfor i in range(100): print('step', i, flush=True); time.sleep(0.2)\"", str(tmp_path))
        busy.background = True
        t0 = time.monotonic()
        got = ""
        while not got and time.monotonic() - t0 < 10:
            got = jobs.watcher_output()
            time.sleep(0.2)
        assert got.startswith(f"Background job {w.id} printed new output") and "tick" in got, got
        assert "step" not in got                                    # 監視の形でない仕事の出力では起こさない
        assert jobs.watcher_output() == ""                          # 同じ仕事は LAPS_PARK_REPORT_SEC あける
        time.sleep(3.0)
        t0, again = time.monotonic(), ""
        while not again and time.monotonic() - t0 < 4:
            again = jobs.watcher_output()
            time.sleep(0.1)
        assert "tick" in again
    finally:
        jobs.kill_all()


@pytest.mark.skipif(sys.platform == "win32", reason="Linux の sh")
def test_parked_run_reports_each_new_watch_line(run):  # noqa: F811
    go, ws, mp = run
    mp.setenv("LAPS_PARK_REPORT_SEC", "1")
    script = [{"calls": [("Bash", {"command": "n=0; while true; do n=$((n+1)); echo tick $n; sleep 2; done",
                                   "run_in_background": True})]},
              {"text": "監視を始めました。"},                 # ここで手番を終える → 待つ → 新しい行で起きる
              {"text": "tick が進んでいます。"},
              {"calls": [("BashOutput", {"id": "bg1", "kill": True})]},
              {"text": "監視を止めました。"}]
    text, a, fake, _ = go(script, "監視して")
    assert a.counters.get("bg_park_watch_wake", 0) >= 1
    assert any("printed new output while you waited" in json_dump(b) and "tick" in json_dump(b) for b in fake.bodies)
    assert not a.counters.get("watch_promise_nudge")        # 待てる仕事が動いていたので「続けます」は止めない


def test_pattern():
    for t in ("監視は 5 分おきに続けます（_scratch/watch.log）。", "5分ごとに確認します", "I'll keep monitoring the job.",
              "Check back in 10 minutes.", "見張りを継続します"):
        assert loop._KEEP_WATCH.search(t), t
    for t in ("監視を止めました。", "5 分で終わりました。", "テストは通りました。", "完了予定は 22:30 です。"):
        assert not loop._KEEP_WATCH.search(t), t
