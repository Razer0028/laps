"""★2026-12-01 夜 ディスクの見張り（オーナー「二度とこの問題が起きないように安全装置を実装してください」）。

12-01 19:04 オーナー機の D:（SATA の SSD）が系から消え（0xC000000E）、D: に入っていたアプリと本体が落ちた。エージェントは D: の
作業場へ大量のファイルを取り込んでいた。

- 判定: 出ている I/O が残ったまま完了が増えない状態が 4 秒続く・知っていたドライブが消える → 止まりかけ。戻りは 10 秒続けて進んでから。
  初めから読めないドライブは「消えた」と言わない（見張れないだけ）。
- 止まりかけたら、エージェントの命令（子孫まで）を一時停止し、戻ったら再開する。2 分戻らなければ再開する（止めっぱなしにしない）。
  15 分に 3 回なら命令を止める。watch は知らせるだけ・off は何もしない。一時停止中の命令も kill で止められる。
- モデルへの知らせ（[Safety] …）と、画面の帯（drive_guard・日本語）。
- DISK_PERFORMANCE の大きさは Windows（64 ビット）の値と同じ 88 バイト。
"""
from __future__ import annotations

import ctypes
import sys
import time
from types import SimpleNamespace

import pytest

from laps.engine import aids
from laps.engine.tools import hostlimit, shell

COUNTER = "import time, pathlib\np = pathlib.Path('n.txt')\nn = 0\nwhile True:\n    n += 1\n    p.write_text(str(n))\n    time.sleep(0.05)\n"


def test_windows_struct_matches_x64():
    assert ctypes.sizeof(hostlimit._DISKPERF) == 88
    assert hostlimit._DISKPERF.QueueDepth.offset == 48 and hostlimit._DISKPERF.QueryTime.offset == 56


def test_stall_and_recovery_rules():
    w = hostlimit.DriveWatch(stall_secs=4, ok_secs=10)
    assert w.update("D:", (100, 0), 0) == "ok"
    assert w.update("D:", (100, 2), 2) == "ok"            # 出ている I/O はあるが、まだ 2 秒
    assert w.update("D:", (100, 2), 4) == "bad" and "stalled 4s" in w.why("D:")
    assert w.update("D:", (120, 0), 6) == "recovering"     # 進み出したが、まだ 10 秒たっていない
    assert w.update("D:", (140, 0), 15) == "recovering"
    assert w.update("D:", (160, 0), 16) == "ok"
    assert w.update("D:", (900, 5), 18) == "ok"            # 完了が増えている間は、出ている I/O が多くても止まりかけではない
    assert w.update("D:", None, 20) == "ok"                # 一時的に読めないだけでは止めない
    assert w.update("D:", None, 22) == "bad" and w.why("D:") == "missing"   # 知っていたドライブが 4 秒読めない＝消えた
    assert w.update("E:", None, 20) == "ok"                # 初めから読めない＝見張れないだけ（止めない）
    w2 = hostlimit.DriveWatch(stall_secs=4)
    assert w2.update("sda", (5, 0), 0) == "ok" and w2.update("sda", (5, 0), 30) == "ok"   # 何もしていないディスクは止まりかけではない


@pytest.mark.skipif(sys.platform == "win32", reason="Linux の /proc/diskstats")
def test_linux_counters_for_the_workspace(tmp_path):
    key = hostlimit.drive_key(str(tmp_path))
    if not key:
        pytest.skip("tmpfs の上（ディスクではない）")
    got = hostlimit.drive_counters([key])
    assert isinstance(got.get(key), tuple) and got[key][0] > 0


def _count(tmp_path) -> int:
    try:
        return int((tmp_path / "n.txt").read_text() or 0)
    except (OSError, ValueError):
        return 0


def _moves(tmp_path, secs=0.6) -> bool:
    a = _count(tmp_path)
    time.sleep(secs)
    return _count(tmp_path) != a


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    feed: dict = {}
    monkeypatch.setattr(hostlimit, "drive_counters", lambda keys: {k: feed.get("s") for k in keys if k})
    monkeypatch.setattr(hostlimit, "drive_key", lambda p: "D:" if p else "")
    monkeypatch.setattr(shell.Jobs, "_guard_start", lambda self: None)   # 本物の時計の見張りの糸を止め、時刻を試験が決める
    (tmp_path / "c.py").write_text(COUNTER)
    j = shell.Jobs()
    j._feed = feed
    yield j
    j.kill_all()


def _start(jobs, tmp_path):
    job = jobs.start(f"{sys.executable} c.py", str(tmp_path))
    job.background = True
    t0 = time.monotonic()
    while not _count(tmp_path) and time.monotonic() - t0 < 10:
        time.sleep(0.05)
    assert _count(tmp_path), job.text()
    return job


@pytest.mark.skipif(sys.platform == "win32", reason="Linux のプロセスグループ")
def test_pauses_while_the_drive_stalls_and_resumes(jobs, tmp_path):
    job = _start(jobs, tmp_path)
    feed = jobs._feed
    for t, s in ((0, (100, 1)), (2, (100, 1))):
        feed["s"] = s
        jobs.drive_check([job], t)
    assert not jobs._paused and _moves(tmp_path)
    jobs.drive_check([job], 4)                              # 4 秒進まない → 一時停止
    assert jobs._paused == [job]
    assert not _moves(tmp_path), "一時停止したのに命令が進んでいる"
    assert "[Safety] L.A.P.S paused this command: drive D: stopped responding" in job.text()
    notes = jobs.notes()
    assert notes[0].startswith(f"[Safety] Paused {job.id} because drive D: stopped responding (D: stalled 4s)")
    feed["s"] = (150, 0)
    jobs.drive_check([job], 6)
    assert jobs._paused and not _moves(tmp_path, 0.3)     # 戻りかけ（まだ再開しない）
    feed["s"] = (200, 0)
    jobs.drive_check([job], 16)
    assert not jobs._paused and _moves(tmp_path), "戻ったのに再開しない"
    assert jobs.notes()[0].startswith(f"[Safety] Resumed {job.id}: drive D: responds again after 12 s")


@pytest.mark.skipif(sys.platform == "win32", reason="Linux のプロセスグループ")
def test_resumes_after_two_minutes_even_if_the_drive_stays_gone(jobs, tmp_path):
    job = _start(jobs, tmp_path)
    jobs._feed["s"] = (100, 1)
    jobs.drive_check([job], 0)
    jobs._feed["s"] = None                                 # ドライブが消えた
    jobs.drive_check([job], 2)
    assert not jobs._paused                                # 2 秒ではまだ止めない
    jobs.drive_check([job], 4)
    assert jobs._paused == [job] and "missing" in jobs.notes()[0]
    jobs.drive_check([job], 60)
    assert jobs._paused
    jobs.drive_check([job], 125)
    assert not jobs._paused and _moves(tmp_path)
    assert "still does not respond" in jobs.notes()[0]
    jobs.drive_check([job], 127)                           # 同じ止まりかけの間は、もう一度は止めない（止めっぱなしの繰り返しにしない）
    assert not jobs._paused


@pytest.mark.skipif(sys.platform == "win32", reason="Linux のプロセスグループ")
def test_stops_commands_when_the_drive_keeps_stalling(jobs, tmp_path):
    job = _start(jobs, tmp_path)
    t = 0
    for _round in range(2):
        jobs._feed["s"] = (t, 1)
        jobs.drive_check([job], t)
        jobs.drive_check([job], t + 4)                     # 止まりかけ → 一時停止
        assert jobs._paused
        jobs._feed["s"] = (t + 50, 0)
        jobs.drive_check([job], t + 6)
        jobs.drive_check([job], t + 17)                    # 戻った → 再開
        assert not jobs._paused
        t += 100
    jobs.notes()
    jobs._feed["s"] = (t, 1)
    jobs.drive_check([job], t)
    jobs.drive_check([job], t + 4)                         # 15 分で 3 回目 → 止める
    assert job.done.wait(10) and job.stop_reason == "drive_stall"
    assert "stopped responding 3 times within 15 minutes" in job.text()
    assert jobs.notes()[0].startswith(f"[Safety] Stopped {job.id} because drive D: stopped responding 3 times")


@pytest.mark.skipif(sys.platform == "win32", reason="Linux のプロセスグループ")
def test_watch_mode_only_tells_and_off_does_nothing(jobs, tmp_path, monkeypatch):
    job = _start(jobs, tmp_path)
    monkeypatch.setenv("LAPS_DRIVE_GUARD", "watch")
    jobs._feed["s"] = (100, 1)
    jobs.drive_check([job], 0)
    jobs.drive_check([job], 4)
    assert not jobs._paused and _moves(tmp_path)
    assert jobs.notes()[0].startswith("[Safety] Drive watch: drive D: stopped responding")
    monkeypatch.setenv("LAPS_DRIVE_GUARD", "0")
    jobs2 = shell.Jobs()
    jobs2.drive_check([job], 0)
    jobs2.drive_check([job], 10)
    assert not jobs2._paused and not jobs2.notes()


@pytest.mark.skipif(sys.platform == "win32", reason="Linux のプロセスグループ")
def test_a_paused_command_can_still_be_killed(jobs, tmp_path):
    job = _start(jobs, tmp_path)
    jobs._feed["s"] = (100, 1)
    jobs.drive_check([job], 0)
    jobs.drive_check([job], 4)
    assert jobs._paused
    t0 = time.monotonic()
    jobs.kill(job)
    assert job.done.wait(5) and time.monotonic() - t0 < 5


@pytest.mark.skipif(sys.platform == "win32", reason="Linux のプロセスグループ")
def test_resume_all_at_exit(jobs, tmp_path):
    job = _start(jobs, tmp_path)
    assert hostlimit.pause_job(job) and not _moves(tmp_path)
    hostlimit.resume_all()
    assert _moves(tmp_path)


def test_screen_notice_in_japanese():
    seen = []
    fake = SimpleNamespace(a=SimpleNamespace(_count=lambda k: seen.append(k), rid="r1",
                                             out=SimpleNamespace(notice=lambda kind, rid, **kw: seen.append((kind, kw["message"])))),
                           last_error="")
    for note, want in (("[Safety] Paused bg3, bg4 because drive D: stopped responding (D: stalled 4s).", "ドライブ D: が応答しなくなりかけた"),
                       ("[Safety] Resumed bg3: drive D: responds again after 12 s.", "ドライブ D: が戻った"),
                       ("[Safety] Resumed bg3 after 120 s although drive D: still does not respond; they may fail", "2 分たった"),
                       ("[Safety] Stopped bg3 because drive D: stopped responding 3 times within 15 minutes", "何度も応答しなくなった"),
                       ("[Safety] Drive watch: drive sda stopped responding (sda stalled 5s)", "ドライブ sda が応答しなくなりかけています")):
        seen.clear()
        aids.Aids.job_note(fake, note)
        kinds = [x for x in seen if isinstance(x, tuple)]
        assert kinds and kinds[0][0] == "drive_guard" and want in kinds[0][1], (note, seen)
    seen.clear()                                            # メモリの非常停止の知らせは今までどおり
    aids.Aids.job_note(fake, "[Safety] Stopped bg2 (python train.py) because the machine was almost out of memory (0.5 GB free)")
    assert [x for x in seen if isinstance(x, tuple)][0][0] == "host_guard_stop"


def test_a_hung_counter_read_does_not_block_the_guard(monkeypatch):
    """固まったドライブの数えを読む所で、見張りの糸（メモリの非常停止も同じ糸）ごと止まらない。"""
    def slow(keys):
        time.sleep(2.0)
        return {k: (1, 0) for k in keys}
    monkeypatch.setattr(hostlimit, "drive_counters", slow)
    t0 = time.monotonic()
    assert hostlimit.drive_counters_timed(["D:"], timeout=0.3) == {"D:": None}
    assert time.monotonic() - t0 < 1.0
    t0 = time.monotonic()
    assert hostlimit.drive_counters_timed(["D:"], timeout=0.3) == {"D:": None}   # 前の読みが返っていない＝読まずに応答なし
    assert time.monotonic() - t0 < 0.2
    time.sleep(2.0)
    monkeypatch.setattr(hostlimit, "drive_counters", lambda keys: {k: (5, 0) for k in keys})
    assert hostlimit.drive_counters_timed(["D:"]) == {"D:": (5, 0)}


@pytest.mark.skipif(sys.platform == "win32", reason="Linux の /proc/diskstats")
def test_integrity_row_shows_whether_the_guard_works(monkeypatch):
    from laps import integrity
    if not hostlimit.drive_key(sys.executable):
        pytest.skip("Python がディスクの上に無い")
    row = integrity.check_drive_guard()[0]
    assert row["id"] == "app.driveguard" and row["status"] == "ok" and "働いています" in row["detail"]
    monkeypatch.setattr(hostlimit, "drive_counters", lambda keys: {})
    assert integrity.check_drive_guard()[0]["status"] == "warn"
    monkeypatch.setenv("LAPS_DRIVE_GUARD", "0")
    assert "切ってあります" in integrity.check_drive_guard()[0]["detail"]
