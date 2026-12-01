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
            "cpu": cpu_cap(), "error": _POOL.get("error") or "",
            "drive_guard": drive_guard_mode(), "drive_error": _DRV.get("error") or ""}


# ── ディスクの見張り（2026-12-01 夜 オーナー「二度とこの問題が起きないように安全装置を実装してください」）──────────
# ★12-01 19:04〜19:07、オーナー機の D:（SATA の SSD）が系から消え（Event 1005・0xC000000E＝No such device）、D: に入っていた
#   アプリと本体（同梱の Python）が読み込みに失敗して落ち、開き直しも 4 回失敗した。エージェントは D: の作業場へ大量のファイルを
#   取り込んでいた（10-08・11-12 も同じ SSD が、小さいファイルを大量に書いている最中に外れた）。
#   ソフトでドライブが消えるのは止められない。ここでするのは「止まりかけたら、エージェントの命令の読み書きをすぐ止めて負荷を
#   下ろす・戻ったら再開する・繰り返すなら止める」。アプリと本体が落ちないようにするのは、プログラムを C: に置くこと（アプリ側の警告）。
#   見張るのは、走っている命令の作業場所のドライブと、本体自身のドライブだけ（関係の無い USB の HDD の起動待ちで止めない）。
#   判定: 出ていく I/O が残っている（Windows: QueueDepth・Linux: in_flight）のに完了数が 1 つも増えない状態が LAPS_DRIVE_STALL_SECS
#   （既定 4 秒）続いた・またはドライブが見えなくなった。数えが読めないドライブは見張らない（見張りの不具合で命令を止めない）。
_DRV: dict = {"h": {}, "error": "", "paused": {}}


def drive_guard_mode() -> str:
    """LAPS_DRIVE_GUARD: pause（既定・止めて再開）/ watch（知らせるだけ）/ off。"""
    v = (os.environ.get("LAPS_DRIVE_GUARD") or "pause").strip().lower()
    if v in ("0", "off", "false", "no"):
        return "off"
    return "watch" if v == "watch" else "pause"


def drive_stall_secs() -> float:
    return float(max(2, _env_int("LAPS_DRIVE_STALL_SECS", 4)))


class _DISKPERF(ctypes.Structure):
    """DISK_PERFORMANCE（winioctl.h・x64 で 88 バイト）。"""
    _fields_ = [("BytesRead", ctypes.c_int64), ("BytesWritten", ctypes.c_int64), ("ReadTime", ctypes.c_int64),
                ("WriteTime", ctypes.c_int64), ("IdleTime", ctypes.c_int64), ("ReadCount", _DW), ("WriteCount", _DW),
                ("QueueDepth", _DW), ("SplitCount", _DW), ("QueryTime", ctypes.c_int64), ("StorageDeviceNumber", _DW),
                ("StorageManagerName", ctypes.c_uint16 * 8)]


_IOCTL_DISK_PERFORMANCE = 0x00070020
_SUSPEND_RESUME = 0x0800
if WIN:
    _k32.CreateFileW.restype = wintypes.HANDLE
    _k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                 wintypes.DWORD, wintypes.HANDLE]
    _k32.DeviceIoControl.restype = wintypes.BOOL
    _k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                     wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    _k32.GetDriveTypeW.restype = wintypes.UINT
    _k32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    _nt = ctypes.WinDLL("ntdll")
    _nt.NtSuspendProcess.argtypes = [wintypes.HANDLE]
    _nt.NtResumeProcess.argtypes = [wintypes.HANDLE]
_INVALID = ctypes.c_void_p(-1).value


def drive_key(path: str) -> str:
    """そのパスが載っているドライブの名前。Windows は "D:"（固定ディスクだけ）・Linux は丸ごとのディスク（sda・nvme0n1）。分からなければ ""。"""
    if not path:
        return ""
    try:
        if WIN:
            d = os.path.splitdrive(os.path.abspath(path))[0].upper()
            if len(d) != 2 or d[1] != ":":
                return ""                                  # UNC（網の向こう）は見ない
            return d if _k32.GetDriveTypeW(d + "\\") == 3 else ""    # DRIVE_FIXED だけ（USB メモリ・網・CD は見ない）
        st = os.stat(path)
        link = os.path.realpath(f"/sys/dev/block/{os.major(st.st_dev)}:{os.minor(st.st_dev)}")
        if not os.path.isdir(link):
            return ""                                      # tmpfs・overlay・網の上
        if os.path.exists(os.path.join(link, "partition")):
            link = os.path.dirname(link)
        return os.path.basename(link)
    except (OSError, ValueError, AttributeError):
        return ""


def _win_counters(key: str):
    h = _DRV["h"].get(key)
    if not h:
        h = _k32.CreateFileW("\\\\.\\" + key, 0, 3, None, 3, 0, None)      # アクセス 0＝管理者でなくても開ける・中身は読まない
        if not h or h == _INVALID:
            _DRV["error"] = f"open {key} {ctypes.get_last_error()}"
            return None
        _DRV["h"][key] = h
    perf = _DISKPERF()
    got = wintypes.DWORD(0)
    if not _k32.DeviceIoControl(h, _IOCTL_DISK_PERFORMANCE, None, 0, ctypes.byref(perf), ctypes.sizeof(perf),
                                ctypes.byref(got), None):
        _DRV["error"] = f"perf {key} {ctypes.get_last_error()}"
        _k32.CloseHandle(h)
        _DRV["h"].pop(key, None)
        return None
    return int(perf.ReadCount) + int(perf.WriteCount), int(perf.QueueDepth)


def _linux_counters(keys) -> dict:
    out: dict = {}
    try:
        with open("/proc/diskstats", encoding="ascii", errors="replace") as f:
            for line in f:
                p = line.split()
                if len(p) >= 12 and p[2] in keys:
                    done = int(p[3]) + int(p[7]) + (int(p[14]) if len(p) >= 15 else 0)   # 読み・書き・discard の完了数
                    out[p[2]] = (done, int(p[11]))                                       # in_flight
    except (OSError, ValueError):
        pass
    return out


def drive_counters(keys) -> dict:
    """ドライブごとの (完了した I/O の数, いま出ている I/O の数)。見えなくなったドライブは None。読めない仕組みなら {}。"""
    keys = sorted({k for k in keys if k})
    if not keys:
        return {}
    try:
        if WIN:
            return {k: _win_counters(k) for k in keys}
        got = _linux_counters(keys)
        return {k: got.get(k) for k in keys} if got else {}
    except Exception as e:  # noqa: BLE001 — 見張りの不具合で命令を止めない
        _DRV["error"] = repr(e)
        return {}


_PROBE = {"busy": False}


def drive_counters_timed(keys, timeout: float = 1.0) -> dict:
    """drive_counters を別の糸で読み、timeout 秒で返らなければ「応答なし」（None）とする。固まったドライブの数えを読む所で、
    見張りの糸（メモリの非常停止も同じ糸）ごと止まらないため。前の読みがまだ返っていなければ、新しく読まずに応答なしとする。"""
    keys = [k for k in keys if k]
    if _PROBE["busy"]:
        return {k: None for k in keys}
    box: dict = {}

    def run() -> None:
        try:
            box["r"] = drive_counters(keys)
        finally:
            _PROBE["busy"] = False

    _PROBE["busy"] = True
    t = threading.Thread(target=run, name="laps-drive-probe", daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        _DRV["error"] = "probe timeout"
        return {k: None for k in keys}
    return box.get("r", {})


class DriveWatch:
    """ドライブが止まりかけたかの判定（測りと切り離して試験できるように）。"""

    def __init__(self, stall_secs: float = 4.0, ok_secs: float = 10.0) -> None:
        self.stall_secs, self.ok_secs = stall_secs, ok_secs
        self.s: dict = {}

    def update(self, key: str, sample, now: float) -> str:
        """1 回の測りを入れて、今の判定 "bad"（止まっている・消えた）/ "ok" / "recovering"（戻りかけ）を返す。"""
        st = self.s.setdefault(key, {"done": None, "last_ok": now, "bad": False, "good_since": None, "why": ""})
        if sample is None:
            if st["done"] is None and not st["bad"]:
                return "ok"                               # 初めから読めない＝見張れないドライブ（消えたとは言わない）
            bad = now - st["last_ok"] >= self.stall_secs  # 一時的に読めないだけで止めない（止まりかけと同じく続いたら）
            if bad:
                st["why"] = "missing"
        else:
            done, queue = sample
            if st["done"] is None or done != st["done"] or queue <= 0:
                st["last_ok"] = now
            st["done"] = done
            bad = now - st["last_ok"] >= self.stall_secs
            if bad:
                st["why"] = f"stalled {int(now - st['last_ok'])}s"
        if bad:
            st["bad"], st["good_since"] = True, None
            return "bad"
        if st["bad"]:
            if st["good_since"] is None:
                st["good_since"] = now
            if now - st["good_since"] < self.ok_secs:
                return "recovering"
            st["bad"] = False
        return "ok"

    def why(self, key: str) -> str:
        return (self.s.get(key) or {}).get("why", "")


def pause_job(job) -> bool:
    """命令とその子孫を一時停止する（Windows: 命令ごとの囲いの中の全部・Linux: プロセスグループに SIGSTOP）。止めた物を覚える。"""
    try:
        if WIN:
            box = getattr(job, "box", None)
            pids = _win_pids(box) if box else [job.proc.pid]
            done = []
            for _round in range(2):                        # 1 回目の間に生まれた子も止める
                for pid in pids:
                    if pid in done:
                        continue
                    h = _k32.OpenProcess(_SUSPEND_RESUME, False, pid)
                    if h:
                        try:
                            if _nt.NtSuspendProcess(h) == 0:
                                done.append(pid)
                        finally:
                            _k32.CloseHandle(h)
                pids = _win_pids(box) if box else []
            if done:
                _DRV["paused"][id(job)] = ("win", done)
            return bool(done)
        import signal
        os.killpg(job.proc.pid, signal.SIGSTOP)
        _DRV["paused"][id(job)] = ("posix", job.proc.pid)
        return True
    except Exception:  # noqa: BLE001
        return False


def resume_job(job) -> None:
    _resume(_DRV["paused"].pop(id(job), None))


def _resume(rec) -> None:
    if not rec:
        return
    try:
        if rec[0] == "win":
            for pid in rec[1]:
                h = _k32.OpenProcess(_SUSPEND_RESUME, False, pid)
                if h:
                    try:
                        _nt.NtResumeProcess(h)
                    finally:
                        _k32.CloseHandle(h)
        else:
            import signal
            os.killpg(rec[1], signal.SIGCONT)
    except Exception:  # noqa: BLE001
        pass


def resume_all() -> None:
    """本体が終わるときに止めたままの命令を残さない（atexit）。"""
    for k in list(_DRV["paused"]):
        _resume(_DRV["paused"].pop(k, None))


import atexit  # noqa: E402
atexit.register(resume_all)
