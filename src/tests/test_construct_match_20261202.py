"""★2026-12-02 Construct の引き当て（オーナー「Lapsのconstructの研究と強化を深くやらせておいて」）。

独立に作った採点の組（scripts/eval_construct.py・110 問）で R@3 0.61→0.81・R@8 0.63→0.86（誤って返す 0.25→0.30）。
- 全角と半角を揃える（ＤＮＳ→dns）・カタカナ語の末尾の長音を落とす（サーバー→サーバ＝両方に当たる）。
- 送り仮名を挟む語（読み込み→読み込・読込）。活用（入れた理由・失敗した話）は 1 語にしない。
- 開発の語の言い換え（oc/construct_terms.json と手の表）は元の語と同じ組・点数の分母に入れない。
- 言い換えの語 1 つだけの当たりは、長く特定の語（firewall・リバースプロキシ）のときだけ返す（job・lock では返さない）。
- 古い記憶の照合用の文は 1 回だけ作り直す（見分けの key は変えない＝取り込みで二重に入らない）。
"""
from __future__ import annotations

import sqlite3
import time

from laps.oc import construct


def _ws(tmp_path, monkeypatch):
    monkeypatch.setenv("LAPS_HOME", str(tmp_path / "home"))
    return str(tmp_path / "ws")


def _add(ws, kind, gist, **kw):
    return construct.add(kind, gist, folder=ws, source="tool", ts=time.time() - 86400, **kw)


def _ids(q, ws, **kw):
    return [h.id for h in construct.search(q, folder=ws, limit=8, min_score=0.15, **kw)]


def test_width_and_long_vowel(tmp_path, monkeypatch):
    ws = _ws(tmp_path, monkeypatch)
    a = _add(ws, "fact", "社内の DNS サーバのアドレスは 10.9.0.53（dnsmasq が動いている）")
    assert a in _ids("ＤＮＳサーバーのアドレスは？", ws)


def test_okurigana_compounds_but_not_inflections():
    terms = {c.term for c in construct.cues("設定を読み込みし直して")}
    assert "読み込" in terms and "読込" in terms
    terms = {c.term for c in construct.cues("StartLimitBurst を入れた理由は？")}
    assert "入れた理由" not in terms and "入理由" not in terms


def test_cross_script_synonym_matches(tmp_path, monkeypatch):
    ws = _ws(tmp_path, monkeypatch)
    a = _add(ws, "fact", "firewall は ufw。許可は 2222/tcp と 443/tcp だけ")
    b = _add(ws, "dead_end", "nginx の reverse proxy で 502。proxy_pass の先が古いポートのままだった")
    assert a in _ids("ファイアウォールで開いているポートは？", ws)
    assert b in _ids("リバースプロキシが 502 を返す", ws)


def test_single_short_synonym_alone_is_not_enough(tmp_path, monkeypatch):
    ws = _ws(tmp_path, monkeypatch)
    _add(ws, "fact", "cron の job は /etc/cron.d/nightly にまとめてある")
    assert _ids("Jenkins のジョブが保留のまま動かない", ws) == []


def test_switch_off_restores_old_cues(monkeypatch):
    monkeypatch.setenv("LAPS_CONSTRUCT_FUZZY", "0")
    terms = {c.term for c in construct.cues("ＤＮＳのサーバーが読み込みに失敗")}
    assert "サーバー" in terms and "読み込" not in terms and "server" not in terms


def test_old_rows_get_normalized_text_once_without_new_keys(tmp_path, monkeypatch):
    ws = _ws(tmp_path, monkeypatch)
    iid = _add(ws, "fact", "ＤＮＳ の設定は /etc/resolv.conf（ＮＭ が書き換える）")
    con = sqlite3.connect(str(construct.db_path()))
    con.execute("UPDATE items SET text=lower(gist)")             # 前の版の照合用の文（全角のまま）
    con.execute("DELETE FROM meta WHERE k='text_ver'")
    con.commit()
    con.close()
    construct._migrated.clear()
    assert iid in _ids("dns の設定", ws)                          # 開いた時に作り直された
    again = construct.add("fact", "ＤＮＳ の設定は /etc/resolv.conf（ＮＭ が書き換える）", folder=ws, source="tool", touch=False)
    assert again == iid                                           # 見分けは変わらない（二重に入らない）
