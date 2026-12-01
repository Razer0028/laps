"""エージェントが走らせる命令の安全装置（2026-12-01 オーナー「エージェントがタスクでホストリソースを使いすぎて pc をクラッシュ
させる問題があるので安全装置を入れて」）。

★11-30 夜、背景の仕事（GPU 2 本 ≈12GB＋ワーカー 6 本 ≈8GB＋孤児の子）でオーナーの 32GB 機が空き 0・コミット超過→再起動した。
  12-01 の見張り（hostload.pressure・0.1.762）は「危ない間は新しい背景の仕事を断る・モデルに知らせる」だけで、走っている物は
  止めず、命令に上限も無かった。ここで 2 段の歯止めを足す。

1. 囲い（Windows の Job Object）: エージェントが走らせる命令を全部 1 つの囲いに入れる。
   - 合計のメモリ（コミット）の上限＝物理メモリの LAPS_JOB_MEMORY_PCT %（既定 50）。超えると PC ではなく、その命令のメモリ確保が失敗する。
   - 優先度は「通常より下」（画面とオーナーのアプリを先に動かす）・CPU の上限 LAPS_JOB_CPU_PCT %（既定 85）。
   - 命令ごとに入れ子の囲いも作る＝どの命令の子孫がどれだけ使っているかを数え、孫まで確実に止められる（taskkill /T は親が先に
     終わった孫を取りこぼす）。
2. 非常停止: 機械のメモリが危ない域（hostload.pressure の危ない側）に入ったら、エージェントが走らせた命令のうち一番メモリを
   使っている物から止める（Jobs の見張りの糸・2 秒ごと）。利用者のプログラムは止めない。

Linux は囲いを使わない（cgroup を任されていない機械が多い）。nice で優先度を下げ、プロセスグループで数えて非常停止だけ。
どれも作れなかった・数えられなかったときは今までどおり走らせる（安全装置の不具合で命令を止めない）。
"""
from __future__ import annotations

import os
import shutil
import sys
import threading

WIN = sys.platform == "win32"
_LOCK = threading.Lock()
_POOL: dict = {"h": None, "tried": False, "error": ""}


def _env_int(name: str, default: int) -> int:
    try:
        return int(str(os.environ.get(name) or default).strip())
    except ValueError:
        return default


def limits_on() -> bool:
    """LAPS_JOB_LIMITS（既定 1・0 で囲いと優先度を使わない）。非常停止は hostload.guard_on（LAPS_HOST_GUARD）が決める。"""
    return (os.environ.get("LAPS_JOB_LIMITS") or "1").strip().lower() not in ("0", "false", "off", "no")


def memory_cap(total: int) -> int:
    """エージェントの命令の合計の上限（バイト）。0 は上限なし。"""
    pct = _env_int("LAPS_JOB_MEMORY_PCT", 50)
    if pct <= 0 or total <= 0:
        return 0
    return int(total * min(pct, 95) / 100)


def cpu_cap() -> int:
    """CPU の上限（%）。0 か 100 以上は上限なし。"""
    pct = _env_int("LAPS_JOB_CPU_PCT", 85)
    return pct if 0 < pct < 100 else 0


# ── Linux: 優先度だけ（nice）──────────────────────────────
def wrap_argv(argv):
    """Linux では命令を nice 10 で走らせる（Windows は囲いの優先度で下げる）。nice が無ければそのまま。"""
    if WIN or not limits_on() or not isinstance(argv, list) or not argv:
        return argv
    nice = shutil.which("nice")
    return [nice, "-n", "10", *argv] if nice else argv


# ── Windows: 囲い（Job Object）──────────────────────────
# 構造体は OS に関係なく作る（Linux の試験で大きさを Windows の値と照らすため・違うと SetInformationJobObject が黙って断る）。
import ctypes
from ctypes import wintypes


_DW = ctypes.c_uint32                    # DWORD は Windows で常に 4 バイト（Linux の wintypes.DWORD は 8 バイトになる）


class _IO(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]


class _BASIC(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", _DW), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", _DW),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", _DW), ("SchedulingClass", _DW)]


class _EXT(ctypes.Structure):
    _fields_ = [("Basic", _BASIC), ("Io", _IO), ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class _CPU(ctypes.Structure):
    _fields_ = [("ControlFlags", _DW), ("CpuRate", _DW)]


class _PMC(ctypes.Structure):
    _fields_ = [("cb", _DW), ("PageFaultCount", _DW)] + \
               [(n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                               "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage",
                                               "PagefileUsage", "PeakPagefileUsage", "PrivateUsage")]


class _PIDS(ctypes.Structure):
    _fields_ = [("Assigned", _DW), ("InList", _DW), ("Ids", ctypes.c_size_t * 1024)]


_EXTENDED, _CPU_RATE, _PID_LIST = 9, 15, 3
_LIMIT_PRIORITY, _LIMIT_JOB_MEMORY, _LIMIT_BREAKAWAY_OK = 0x20, 0x200, 0x800
_BELOW_NORMAL = 0x4000
_CPU_ENABLE, _CPU_HARD_CAP = 0x1, 0x4
_QUERY_LIMITED, _VM_READ = 0x1000, 0x0010

if WIN:
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _k32.SetInformationJobObject.restype = wintypes.BOOL
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _k32.AssignProcessToJobObject.restype = wintypes.BOOL
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.QueryInformationJobObject.restype = wintypes.BOOL
    _k32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                               ctypes.POINTER(wintypes.DWORD)]
    _k32.TerminateJobObject.restype = wintypes.BOOL
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
    _k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]


def _pool():
    """全部の命令を入れる囲い（1 つ・作れなければ None）。"""
    if not WIN or not limits_on():
        return None
    with _LOCK:
        if _POOL["tried"]:
            return _POOL["h"]
        _POOL["tried"] = True
        try:
            from ...oc.hostload import _memory
            total = int((_memory() or {}).get("total") or 0)
            h = _k32.CreateJobObjectW(None, None)
            if not h:
                _POOL["error"] = f"CreateJobObject {ctypes.get_last_error()}"
                return None
            info = _EXT()
            flags = _LIMIT_PRIORITY | _LIMIT_BREAKAWAY_OK       # 自分で抜けると名乗る子（アプリの起動）は止めない
            info.Basic.PriorityClass = _BELOW_NORMAL
            cap = memory_cap(total)
            if cap:
                flags |= _LIMIT_JOB_MEMORY
                info.JobMemoryLimit = cap
            info.Basic.LimitFlags = flags
            if not _k32.SetInformationJobObject(h, _EXTENDED, ctypes.byref(info), ctypes.sizeof(info)):
                _POOL["error"] = f"limits {ctypes.get_last_error()}"
            pct = cpu_cap()
            if pct:
                cpu = _CPU(_CPU_ENABLE | _CPU_HARD_CAP, pct * 100)
                _k32.SetInformationJobObject(h, _CPU_RATE, ctypes.byref(cpu), ctypes.sizeof(cpu))   # 古い Windows は断る（上限なしで続ける）
            _POOL["h"] = h
            _POOL["cap"] = cap
            return h
        except Exception as e:  # noqa: BLE001 — 囲いの不具合で命令を止めない
            _POOL["error"] = repr(e)
            return None


def contain(proc) -> object | None:
    """走らせた直後の命令を囲いに入れる。返すのは命令ごとの囲い（数える・止めるため）か None。
    ★Popen の直後に入れる（シェルが子を作る前・数十 ms の隙はある＝その間の子は囲いの外。親が囲いの中なら、後の子は入る）。"""
    if not WIN or not limits_on():
        return None
    handle = getattr(proc, "_handle", None)
    if not handle:
        return None
    pool = _pool()
    try:
        if pool and not _k32.AssignProcessToJobObject(pool, int(handle)):
            _POOL["error"] = f"assign {ctypes.get_last_error()}"
        own = _k32.CreateJobObjectW(None, None)       # 命令ごと（囲いの中の入れ子）
        if own and _k32.AssignProcessToJobObject(own, int(handle)):
            return own
        if own:
            _k32.CloseHandle(own)
    except Exception:  # noqa: BLE001
        pass
    return None


def release(box) -> None:
    if WIN and box:
        try:
            _k32.CloseHandle(box)
        except Exception:  # noqa: BLE001
            pass


def terminate(box) -> bool:
    """命令ごとの囲いの中を全部止める（孫まで）。"""
    if not WIN or not box:
        return False
    try:
        return bool(_k32.TerminateJobObject(box, 1))
    except Exception:  # noqa: BLE001
        return False


def _win_pids(box) -> list[int]:
    """命令ごとの囲いの中のプロセスの番号（JOBOBJECT_BASIC_PROCESS_ID_LIST）。"""
    ids = _PIDS()
    if not _k32.QueryInformationJobObject(box, _PID_LIST, ctypes.byref(ids), ctypes.sizeof(ids), None):
        return []
    return [int(ids.Ids[i]) for i in range(min(int(ids.InList), 1024))]


def _win_private(pid: int) -> int:
    h = _k32.OpenProcess(_QUERY_LIMITED | _VM_READ, False, pid)
    if not h:
        h = _k32.OpenProcess(_QUERY_LIMITED, False, pid)
    if not h:
        return 0
    try:
        pmc = _PMC()
        pmc.cb = ctypes.sizeof(_PMC)
        if _k32.K32GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
            return int(pmc.PrivateUsage or pmc.PagefileUsage)
        return 0
    finally:
        _k32.CloseHandle(h)


def _linux_group(pgid: int) -> int:
    """プロセスグループ（start_new_session の命令とその子）の常駐メモリの合計。"""
    page = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
    total = 0
    try:
        names = os.listdir("/proc")
    except OSError:
        return 0
    for d in names:
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/stat", encoding="ascii", errors="replace") as f:
                st = f.read()
            fields = st[st.rindex(")") + 2:].split()
            if int(fields[2]) != pgid:                 # 5 番目＝pgrp（")" の後ろの 3 番目）
                continue
            with open(f"/proc/{d}/statm", encoding="ascii") as f:
                total += int(f.read().split()[1]) * page
        except (OSError, ValueError, IndexError):
            continue
    return total


def job_memory(job) -> int:
    """その命令と、その命令が起こした子孫が使っているメモリ（バイト）。数えられなければ 0。"""
    try:
        if WIN:
            box = getattr(job, "box", None)
            if box:
                return sum(_win_private(p) for p in _win_pids(box))
            return _win_private(job.proc.pid)
        return _linux_group(job.proc.pid)
    except Exception:  # noqa: BLE001
        return 0


_OOM = None


def oom_hint(text: str) -> str:
    """命令がメモリ不足で失敗したらしいとき、上限のことをモデルへ一言（囲いの上限に当たると PC ではなく命令のメモリ確保が失敗する）。"""
    global _OOM
    if not limits_on():
        return ""
    if _OOM is None:
        import re
        _OOM = re.compile(r"MemoryError|out of memory|bad_alloc|Cannot allocate memory|OutOfMemory|insufficient (system )?memory|"
                          r"0xC0000017|not enough memory|Killed$|メモリが不足", re.I | re.M)
    if not _OOM.search(text[-20000:] if text else ""):
        return ""
    cap = int(_POOL.get("cap") or 0)
    lim = (f" Commands started by L.A.P.S may use at most {cap / 2**30:.1f} GB together (a safety limit so the PC does not crash)."
           if cap else "")
    return ("This command ran out of memory." + lim + " Use less memory (smaller batches, fewer workers or processes, smaller "
            "models or images) instead of running it again as is, or ask the user.")


def status() -> dict:
    """画面と試験のための状態（囲いが効いているか・上限）。"""
    return {"limits": limits_on(), "pool": bool(_POOL.get("h")), "cap": int(_POOL.get("cap") or 0),
            "cpu": cpu_cap(), "error": _POOL.get("error") or ""}
