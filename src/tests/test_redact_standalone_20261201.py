"""★2026-12-01 記録の受け手（/usr/local/lib/blackwall-telemetry/ingest.py）は redact.py を単独で読み込む（パッケージの外）。

redact.py の中の `from . import paths` が伏せるたびに転び、受け手の 169 件中 142 件が gate=error になっていた（二重目の濾し器が
効いていなかった）。受け手と同じ読み込み方で、伏せられることを確かめる。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import laps


def _load_standalone():
    path = Path(laps.__file__).resolve().parent / "redact.py"
    spec = importlib.util.spec_from_file_location("bw_telem_redact_test", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod          # 受け手と同じ（dataclass のため exec の前に登録）
    try:
        spec.loader.exec_module(mod)
    finally:
        pass
    return mod


def test_redact_works_when_loaded_outside_the_package():
    mod = _load_standalone()
    mod._SALT_CACHE = None
    tok = "-".join(["sk", "ant", "api03", "A" * 80])     # 値の形を 1 行に書かない（実物のソースの誤爆の試験に掛からないように）
    r = mod.redact_obj({"text": f"key={tok} done"})
    assert tok not in str(r.text)
    assert r.count >= 1
    sys.modules.pop("bw_telem_redact_test", None)
