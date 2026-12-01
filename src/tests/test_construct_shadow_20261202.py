"""★2026-12-02 Construct の研究（オーナー「Lapsのconstructの研究と強化を深くやらせておいて」）: 呼ぶべき場面の数えを本体へ戻す。

10-30 に走行の本体を作り直した時、shadow_*（当たる記憶があったのに呼ばなかったか）を移し忘れ、Gyro-M の 277 走行で 0 だった。
- 依頼の始め・道具の失敗・初めて触るファイルで当たる記憶があれば construct_shadow_{start,fail,file} を数える（モデルには見せない）。
- 走行の終わりに construct_shadow_runs、その後に Construct を呼んだら construct_shadow_followed。
- 当たる記憶が無い走行では数えない。
"""
from __future__ import annotations

import time

from laps.oc import construct
from tests.test_engine_aids_20261030 import run, sent  # noqa: F401  (pytest の fixture を使う)


def _seed(ws, kind, gist, **kw):
    iid = construct.add(kind, gist, folder=str(ws), source="user", ts=time.time() - 86400 * 3, **kw)
    assert iid
    return iid


def test_start_shadow_counted_without_showing(run, monkeypatch):  # noqa: F811
    go, ws, mp = run
    mp.setenv("LAPS_CONSTRUCT_AUTO", "0")                  # 自動の断片とは別に、数えだけが動くこと
    _seed(ws, "dead_end", "frobnicate_cache の再生成は make regen-cache でないと壊れる（直に rm すると索引がずれる）")
    script = [{"calls": [("Glob", {"pattern": "*.nope"})]}, {"text": "見つかりませんでした。"}]
    _, a, fake, _ = go(script, "frobnicate_cache を作り直して")
    assert a.counters.get("construct_shadow_start") == 1
    assert a.counters.get("construct_shadow_runs") == 1 and not a.counters.get("construct_shadow_followed")
    assert "regen-cache" not in sent(fake, 0)              # モデルには見せていない


def test_followed_when_the_model_recalls(run):  # noqa: F811
    go, ws, mp = run
    mp.setenv("LAPS_CONSTRUCT_AUTO", "0")
    _seed(ws, "dead_end", "frobnicate_cache の再生成は make regen-cache でないと壊れる（直に rm すると索引がずれる）")
    script = [{"calls": [("Construct", {"query": "frobnicate_cache 作り直し"})]}, {"text": "前の記録を見ました。"}]
    _, a, fake, _ = go(script, "frobnicate_cache を作り直して")
    assert a.counters.get("construct_shadow_runs") == 1 and a.counters.get("construct_shadow_followed") == 1


def test_failure_and_first_file_shadows(run):  # noqa: F811
    go, ws, mp = run
    mp.setenv("LAPS_CONSTRUCT_AUTO", "0")
    (ws / "zorbtool.cfg").write_text("x=1\n")
    _seed(ws, "dead_end", "zorbtool.cfg を直に書き換えると起動しない。zorbctl reload で読み直す")
    _seed(ws, "fact", "quuxlint が E1234 unknown flavor を出したら quuxlint --flavor=strict を付ける")
    script = [{"calls": [("Read", {"file_path": str(ws / "zorbtool.cfg")})]},
              {"calls": [("Bash", {"command": "echo 'quuxlint: error E1234 unknown flavor' >&2; exit 3"})]},
              {"text": "失敗しました。"}]
    _, a, fake, _ = go(script, "設定を見て")
    assert a.counters.get("construct_shadow_file") == 1, a.counters
    assert a.counters.get("construct_shadow_fail") == 1, a.counters


def test_no_count_without_a_matching_memory(run):  # noqa: F811
    go, ws, mp = run
    _seed(ws, "fact", "まったく関係のない記録: 夕方のバックアップは 18 時")
    script = [{"calls": [("Glob", {"pattern": "*.nope"})]}, {"text": "見つかりませんでした。"}]
    _, a, fake, _ = go(script, "frobnicate_cache を作り直して")
    assert not any(k.startswith("construct_shadow") for k in a.counters), a.counters


def test_correction_repeat_same_vs_cross(tmp_path, monkeypatch):
    """同じ会話の言い直し（文脈に見えている）と、別の会話をまたいだ言い直し（記憶が効くべき場面）を分けて返す。"""
    monkeypatch.setenv("LAPS_HOME", str(tmp_path / "home"))
    ws = str(tmp_path / "ws")
    iid, rep = construct.note_correction("型ヒントを付けないでください（calc.py の関数に）", folder=ws, session="s1")
    assert iid and rep == ""
    _, rep = construct.note_correction("calc.py の関数に型ヒントを付けないで", folder=ws, session="s1")
    assert rep == "same"
    _, rep = construct.note_correction("また calc.py に型ヒントが付いている。型ヒントを付けないで", folder=ws, session="s2")
    assert rep == "cross"


def test_open_fact_tells_which_work_it_came_from(tmp_path, monkeypatch):
    """帳面から取った事実（本文なし）を開いたら、同じ会話の作業の記録（依頼と結果）を 1 行添える。"""
    monkeypatch.setenv("LAPS_HOME", str(tmp_path / "home"))
    ws = str(tmp_path / "ws")
    construct.add("episode", "依頼「ログの回転を設定して」→ 完了・書き換え: /etc/logrotate.d/app", folder=ws, session="s9", source="harness")
    fid = construct.add("fact", "app のログは /var/log/app/app.log に出る（journald には出ない）", folder=ws, session="s9", source="model")
    out = construct.open_memory(fid, "ログの場所を確かめるため", folder=ws)
    assert "Found during: 依頼「ログの回転を設定して」→ 完了" in out and "書き換え" not in out.split("Found during:")[1].splitlines()[0]
    lone = construct.add("fact", "別の会話の事実で作業の記録が無い物（frobnicate の設定は 2 か所）", folder=ws, session="s10", source="model")
    assert "Found during" not in construct.open_memory(lone, "設定の場所を確かめるため", folder=ws)
