"""★2026-12-01 頭からの読み直しが何の後に起きたかを記録に残す（11-17〜12-01 で 40 回・356 万トークン・原因が分けられなかった）。"""
from __future__ import annotations

from tests.test_engine_20261030 import env  # noqa: F401

FULL = {"prompt_n": 50000, "cache_n": 0}
WARM = {"prompt_n": 300, "cache_n": 49000}


def test_first_turn_reread_is_run_start(env):  # noqa: F811
    a, fake, rec, ws = env([{"text": "done", "timings": FULL}])
    a.run("hello there, please answer")
    assert a.counters.get("reread_from_start") == 1
    assert a.counters.get("reread_after:run_start") == 1


def test_reread_after_a_tool_names_what_grew(env):  # noqa: F811
    a, fake, rec, ws = env([{"calls": [("Write", {"file_path": "a.txt", "content": "hi"})], "timings": WARM},
                            {"text": "a.txt を作りました。", "timings": FULL}])
    a.run("a.txt を作ってください")
    assert a.counters.get("reread_from_start") == 1
    after = {k for k in a.counters if k.startswith("reread_after")}
    assert a.counters.get("reread_after_tool:Write") == 1
    assert after and "reread_after:run_start" not in after
    assert not any(k.startswith(("reread_after:engine", "reread_after:tool_ms", "reread_after:tool_calls")) for k in after)


def test_no_reread_no_after(env):  # noqa: F811
    a, fake, rec, ws = env([{"text": "done", "timings": WARM}])
    a.run("hello there, please answer")
    assert not any(k.startswith("reread_after:") for k in a.counters)
