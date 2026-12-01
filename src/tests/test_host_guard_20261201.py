"""★2026-12-01 メモリ切れの見張り（オーナーの機械が背景の仕事でメモリを使い切り、再起動した・11-30 夜）。

背景の仕事が動いている間、メモリが危なくなったら待ちを切り上げてモデルへ知らせる（1 つの状態は 1 回）。
危ない間は新しい背景の仕事を起こさない（前で走る命令・見るだけの命令は通す）。収まる線は入る線より上（ちらつかない）。
"""
from __future__ import annotations

import sys
import threading

import pytest

from laps.engine.tools import Ctx, shell
from laps.oc import hostload

GB = 2**30


@pytest.fixture
def mem(monkeypatch):
    state = {"total": 32 * GB, "avail": 16 * GB}
    monkeypatch.setattr(hostload, "_memory", lambda: dict(state))
    monkeypatch.setattr(hostload, "_top_memory", lambda n=3: [("python.exe", 20 * GB)])
    monkeypatch.setitem(hostload._PRESS, "at", -1e9)
    monkeypatch.setitem(hostload._PRESS, "on", False)
    monkeypatch.delenv("LAPS_HOST_GUARD", raising=False)
    monkeypatch.delenv("LAPS_HOSTLOAD", raising=False)

    def set_avail(gb: float) -> None:
        state["avail"] = int(gb * GB)
        hostload._PRESS["at"] = -1e9          # 控えを捨てて測り直させる
    return set_avail


def _ctx(tmp_path):
    return Ctx(workspace=str(tmp_path), root=tmp_path, cancel=threading.Event(), preempt=threading.Event(), jobs=shell.Jobs())


def test_pressure_has_hysteresis(mem):
    assert hostload.pressure()["on"] is False
    mem(1.2)                                   # 32GB の 5%＝1.6GB を下回る
    assert hostload.pressure()["on"] is True
    mem(2.0)                                   # 入る線は越えたが、抜ける線（8%＝2.56GB）はまだ
    assert hostload.pressure()["on"] is True
    mem(3.0)
    assert hostload.pressure()["on"] is False


def test_windows_commit_counts(monkeypatch, mem):
    monkeypatch.setattr(hostload, "_memory", lambda: {"total": 32 * GB, "avail": 10 * GB,
                                                       "commit_total": 64 * GB, "commit_avail": 1 * GB})
    assert hostload.pressure()["on"] is True
    assert "commit" in hostload.pressure_text(hostload.pressure())


def test_guard_can_be_switched_off(monkeypatch, mem):
    mem(0.5)
    monkeypatch.setenv("LAPS_HOST_GUARD", "0")
    assert hostload.pressure()["on"] is False


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX のシェルで試す")
def test_note_once_then_again_when_worse(tmp_path, mem):
    ctx = _ctx(tmp_path)
    r = shell.bash({"command": "sleep 30", "run_in_background": True}, ctx)
    assert "Started in the background" in r.output
    assert not any("out of memory" in n for n in ctx.jobs.notes())
    mem(1.2)
    job = next(iter(ctx.jobs.items.values()))
    assert ctx.jobs.needs_look(job) is True    # 長い BashOutput の待ちも切り上げる
    notes = ctx.jobs.notes()
    assert any("almost out of memory" in n and "python.exe" in n and "sleep 30" in n for n in notes)
    assert ctx.jobs.needs_look(job) is False   # 同じ状態は 1 回だけ
    assert not any("out of memory" in n for n in ctx.jobs.notes())
    mem(0.6)                                   # 0.5GB 以上悪くなった
    assert any("almost out of memory" in n for n in ctx.jobs.notes())
    ctx.jobs.kill_all()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX のシェルで試す")
def test_refuses_new_background_but_runs_foreground(tmp_path, mem):
    ctx = _ctx(tmp_path)
    mem(1.0)
    r = shell.bash({"command": "sleep 30", "run_in_background": True}, ctx)
    assert not r.ok and r.kind == "denied" and "Not started" in r.output and not ctx.jobs.items
    r = shell.bash({"command": "echo hi"}, ctx)          # 前で走る命令（止める・調べる道）は通し、警告を添える
    assert r.ok and "hi" in r.output and "almost out of memory" in r.output
    r = shell.bash({"command": "ls", "run_in_background": True}, ctx)   # 見るだけの命令は背景でも通す
    assert r.ok
    mem(4.0)
    r = shell.bash({"command": "sleep 1", "run_in_background": True}, ctx)
    assert r.ok and "Started in the background" in r.output
    ctx.jobs.kill_all()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX のシェルで試す")
def test_no_note_without_background_jobs(tmp_path, mem):
    ctx = _ctx(tmp_path)
    mem(1.0)
    assert ctx.jobs.notes() == []


@pytest.mark.parametrize("total_gb,avail_gb,on", [
    (128, 5.0, True),      # 1GiB より多いが 5%（6.4GB）を割る
    (128, 7.0, False),
    (8, 0.9, True),        # 5%（0.4GB）より多いが 1GiB を割る
    (8, 1.2, False),
])
def test_threshold_is_the_larger_of_bytes_and_fraction(monkeypatch, mem, total_gb, avail_gb, on):
    monkeypatch.setattr(hostload, "_memory", lambda: {"total": total_gb * GB, "avail": int(avail_gb * GB)})
    assert hostload.pressure()["on"] is on


def test_clear_line_is_the_larger_of_bytes_and_fraction(monkeypatch, mem):
    st = {"total": 8 * GB, "avail": int(0.5 * GB)}
    monkeypatch.setattr(hostload, "_memory", lambda: dict(st))
    assert hostload.pressure()["on"] is True
    st["avail"] = int(1.4 * GB)                 # 8%（0.64GB）は越えたが 1.5GiB はまだ
    hostload._PRESS["at"] = -1e9
    assert hostload.pressure()["on"] is True
    st["avail"] = int(1.6 * GB)
    hostload._PRESS["at"] = -1e9
    assert hostload.pressure()["on"] is False


def test_cached_for_a_few_seconds(monkeypatch, mem):
    calls = []
    monkeypatch.setattr(hostload, "_memory", lambda: calls.append(1) or {"total": 32 * GB, "avail": 16 * GB})
    for _ in range(20):
        hostload.pressure()
    assert len(calls) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX のシェルで試す")
def test_bashoutput_wait_is_cut_short(tmp_path, mem):
    """長い待ち（BashOutput の wait）の途中でメモリが危なくなったら、待ちきらずに戻り、知らせが届く。"""
    import time
    ctx = _ctx(tmp_path)
    r = shell.bash({"command": "sleep 60", "run_in_background": True}, ctx)
    jid = next(iter(ctx.jobs.items))
    threading.Timer(1.0, lambda: mem(1.0)).start()
    t0 = time.monotonic()
    r = shell.bash_output({"id": jid, "wait": 40}, ctx)
    took = time.monotonic() - t0
    assert took < 15, took
    assert any("almost out of memory" in n for n in ctx.jobs.notes())
    ctx.jobs.kill_all()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX のシェルで試す")
def test_refuses_stdin_job_too(tmp_path, mem):
    ctx = _ctx(tmp_path)
    mem(1.0)
    r = shell.bash({"command": f'"{sys.executable}" -c "input()"', "stdin": True}, ctx)   # cat は見るだけの命令として通る
    assert not r.ok and r.kind == "denied" and not ctx.jobs.items
