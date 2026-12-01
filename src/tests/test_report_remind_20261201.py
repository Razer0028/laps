"""★2026-12-01 途中の報告（オーナー「思考の量が多いのは思考以外に出力を使ってないせい」「途中やツール実行時の報告の仕組みもない」）。

- 本文を書かずに道具だけの手番が 5 回続いたら、道具の結果の末尾に「次の道具の前に利用者へ 2〜3 文」を一言添える（止めない）。
- 道具の前に本文で報告した手番があれば数え直す。並べて呼んだ道具は 1 手番として数える。
- LAPS_REPORT_REMIND=0 で切る。前置きは「見つけた事と次の手は本文で」・progress は道具の行の見出し。
"""
from __future__ import annotations

from laps.engine import loop, prompt
from tests.test_engine_aids_20261030 import run, sent  # noqa: F401  (pytest の fixture を使う)

NOTE = "has not heard from you for"


def _glob(i):
    return ("Glob", {"pattern": f"*{i}.nope"})


def test_silent_steps_get_a_report_note(run):  # noqa: F811
    go, ws, _ = run
    script = [{"calls": [_glob(i)]} for i in range(5)] + [{"text": "見つかりませんでした。"}]
    _, a, fake, _ = go(script, "探して")
    assert a.counters.get("report_nudge") == 1
    assert NOTE in sent(fake) and "write two or three short sentences to the user" in sent(fake)


def test_reporting_in_the_message_resets_the_count(run):  # noqa: F811
    go, ws, _ = run
    script = [{"calls": [_glob(i)]} for i in range(3)]
    script += [{"text": "3 か所を見ましたが、まだ見つかりません。次は別の名前で探します。", "calls": [_glob(3)]}]
    script += [{"calls": [_glob(i)]} for i in range(4, 7)] + [{"text": "見つかりませんでした。"}]
    _, a, fake, _ = go(script, "探して")
    assert not a.counters.get("report_nudge")
    assert a.counters.get("report_text") == 1
    assert NOTE not in sent(fake)


def test_parallel_calls_count_as_one_step(run):  # noqa: F811
    go, ws, _ = run
    script = [{"calls": [_glob(f"{i}a"), _glob(f"{i}b"), _glob(f"{i}c")]} for i in range(4)] + [{"text": "見つかりませんでした。"}]
    _, a, fake, _ = go(script, "探して")
    assert not a.counters.get("report_nudge")          # 道具は 12 本でも手番は 4


def test_switch_off(run):  # noqa: F811
    go, ws, mp = run
    mp.setenv("LAPS_REPORT_REMIND", "0")
    script = [{"calls": [_glob(i)]} for i in range(6)] + [{"text": "見つかりませんでした。"}]
    _, a, fake, _ = go(script, "探して")
    assert not a.counters.get("report_nudge") and NOTE not in sent(fake)


def test_prompt_asks_for_reports_in_the_message():
    p = prompt.PROGRESS
    assert "not your thinking" in p and "before the next tool call" in p and "Do not narrate every routine call" in p
    assert loop.PROGRESS_FIELD["description"] == "A few words for the user: what this call does."
