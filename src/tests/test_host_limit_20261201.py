"""★2026-12-01 安全装置（オーナー「エージェントがタスクでホストリソースを使いすぎて pc をクラッシュさせる問題があるので安全装置を入れて」）。

- Linux: 命令は nice 10 で走る（LAPS_JOB_LIMITS=0 で外す）。命令と子孫のメモリをプロセスグループで数える。
- 非常停止: 機械のメモリが危ない域に入ったら、エージェントの命令のうち一番メモリを使っている物を止め、出力とモデルへの知らせに
  理由を残す。小さい命令（256MB 未満）は止めない。見張りの糸は走っている命令がある間だけ測る。
- Windows の囲い（Job Object）の構造体の大きさは Windows（64 ビット）の値と同じ（違うと SetInformationJobObject が黙って断る）。
"""
from __future__ import annotations

import ctypes
import os
import sys
import time

import pytest

from laps.engine.tools import hostlimit, shell

ALLOC = "import time; b = bytearray({n} * 1024 * 1024); b[::4096] = b'x' * len(b[::4096]); print('ready', flush=True); time.sleep(60)"


def _wait_ready(job, secs=20):
    t0 = time.monotonic()
    while b"ready" not in job.buf and time.monotonic() - t0 < secs:
        time.sleep(0.1)
    assert b"ready" in job.buf, job.text()


def test_windows_structs_match_x64_sizes():
    assert ctypes.sizeof(hostlimit._BASIC) == 64
    assert ctypes.sizeof(hostlimit._IO) == 48
    assert ctypes.sizeof(hostlimit._EXT) == 144 and hostlimit._EXT.JobMemoryLimit.offset == 120
    assert ctypes.sizeof(hostlimit._CPU) == 8
    assert ctypes.sizeof(hostlimit._PMC) == 80
    assert hostlimit._PIDS.Ids.offset == 8


def test_caps_from_env(monkeypatch):
    monkeypatch.setenv("LAPS_JOB_MEMORY_PCT", "50")
    assert hostlimit.memory_cap(32 * 2**30) == 16 * 2**30
    monkeypatch.setenv("LAPS_JOB_MEMORY_PCT", "0")
    assert hostlimit.memory_cap(32 * 2**30) == 0
    monkeypatch.setenv("LAPS_JOB_MEMORY_PCT", "200")
    assert hostlimit.memory_cap(100) == 95
    monkeypatch.setenv("LAPS_JOB_CPU_PCT", "85")
    assert hostlimit.cpu_cap() == 85
    monkeypatch.setenv("LAPS_JOB_CPU_PCT", "100")
    assert hostlimit.cpu_cap() == 0


@pytest.mark.skipif(sys.platform == "win32", reason="Linux の nice")
def test_commands_run_at_lower_priority(monkeypatch, tmp_path):
    jobs = shell.Jobs()
    try:
        job = jobs.start("python3 -c \"import os; print('nice', os.nice(0))\"", str(tmp_path))
        job.done.wait(20)
        base = os.nice(0)                                  # 試験の環境が元から下げていることがある（nice は 19 で止まる）
        assert f"nice {min(19, base + 10)}" in job.text()
        monkeypatch.setenv("LAPS_JOB_LIMITS", "0")
        job = jobs.start("python3 -c \"import os; print('nice', os.nice(0))\"", str(tmp_path))
        job.done.wait(20)
        assert f"nice {base}" in job.text()
    finally:
        jobs.kill_all()


@pytest.mark.skipif(sys.platform == "win32", reason="Linux のプロセスグループ")
def test_counts_children_and_stops_the_biggest(tmp_path):
    jobs = shell.Jobs()
    try:
        big = jobs.start("python3 -c \"" + ALLOC.format(n=320) + "\" & wait", str(tmp_path))       # 子（孫）が使う
        small = jobs.start("python3 -c \"" + ALLOC.format(n=8) + "\"", str(tmp_path))
        _wait_ready(big)
        _wait_ready(small)
        assert hostlimit.job_memory(big) >= 300 * 2**20
        assert hostlimit.job_memory(small) < 100 * 2**20
        p = {"on": True, "mem": {"total": 32 * 2**30, "avail": 600 * 2**20}}
        got = jobs.guard_stop([big, small], p)
        assert got is big and big.stop_reason == "host_memory"
        assert big.done.wait(10) and not small.done.is_set()
        assert "[Safety] L.A.P.S stopped this command" in big.text() and "0.6 GB free of 32.0 GB" in big.text()
        notes = jobs.notes()
        assert notes and notes[0].startswith("[Safety] Stopped " + big.id)
        # 子孫まで止まった（グループに誰も残っていない）
        time.sleep(0.5)
        assert hostlimit.job_memory(big) == 0
        # 小さい命令しか無ければ止めない
        assert jobs.guard_stop([small], p) is None and not small.done.is_set()
    finally:
        jobs.kill_all()


@pytest.mark.skipif(sys.platform == "win32", reason="Linux のプロセスグループ")
def test_watchdog_stops_when_memory_runs_out(tmp_path, monkeypatch):
    from laps.oc import hostload
    monkeypatch.setattr(shell.Jobs, "GUARD_EVERY", 0.2)
    state = {"on": False}
    monkeypatch.setattr(hostload, "guard_on", lambda: True)
    monkeypatch.setattr(hostload, "pressure", lambda max_age=5.0: {"on": state["on"], "mem": {"total": 8 * 2**30, "avail": 300 * 2**20}})
    jobs = shell.Jobs()
    try:
        job = jobs.start("python3 -c \"" + ALLOC.format(n=300) + "\"", str(tmp_path))
        _wait_ready(job)
        time.sleep(0.8)
        assert not job.done.is_set()                    # 危なくない間は止めない
        state["on"] = True
        assert job.done.wait(10), "見張りが止めなかった"
        assert job.stop_reason == "host_memory"
    finally:
        jobs.kill_all()


def test_guard_off_by_env(tmp_path, monkeypatch):
    monkeypatch.setenv("LAPS_HOST_GUARD", "0")
    from laps.oc import hostload
    assert hostload.guard_on() is False


def test_out_of_memory_failure_gets_a_hint(monkeypatch):
    monkeypatch.setitem(hostlimit._POOL, "cap", 16 * 2**30)
    h = hostlimit.oom_hint("Traceback (most recent call last):\nMemoryError\n")
    assert "ran out of memory" in h and "16.0 GB together" in h
    assert hostlimit.oom_hint("SyntaxError: invalid syntax") == ""
    monkeypatch.setenv("LAPS_JOB_LIMITS", "0")
    assert hostlimit.oom_hint("MemoryError") == ""
