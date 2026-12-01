"""★2026-12-01 伏せ字の誤爆: f-string の差し込みとハッシュの方式名を値と見なさない（見逃しを増やさないことも確かめる）。

relay.py の利用者向けの文言（最小の文字数を f-string で差し込む所）と、パスワードの保存の方式名を書いた説明の行が伏せられ、
走行の記録で Read したコードの行が読めなくなっていた。test_redact.py の「実物のソースに当てて誤爆」が 11-14 から落ちていた原因の一つ。
★試験の値は実行時に組み立てる（ソースに秘密の形を書くと、実物のソースに当てる試験に自分が引っかかる）。
"""
from __future__ import annotations

from laps.redact import redact

SALT = b"\x01" * 16
PW = "pass" + "word"


def test_fstring_placeholder_is_not_a_value():
    for s in (f'message = f"{PW}は {{PASSWORD_MIN}} 文字以上にしてください"',
              f"{PW}={{cfg.min_len}}",
              f"{PW}: {{args[0]!r}}",
              f"{PW}={{n:>4}}",
              f"{PW}は {{a.b[0]!r:>10}} です"):
        r = redact(s, salt=SALT)
        assert r.count == 0, (s, r.text)


def test_hash_algorithm_name_is_not_a_value():
    for s in (f"{PW}は scrypt・認証情報は sha256 だけを持つ", f"{PW}: bcrypt", f"{PW}=argon2id"):
        r = redact(s, salt=SALT)
        assert r.count == 0, (s, r.text)


def test_real_looking_values_are_still_hidden():
    """方式名で始まるだけの値・記号の混じった値は今までどおり伏せる（全体一致だけで外す）。
    ★波かっこで囲んだ値（`=` の直後が `{`）は直す前から伏せない扱い（雛形の頭と見る）＝この変更の前後で同じ。"""
    for v in ("Qz8!" + "vR2#pLm9", "scrypt" + "Kq9#z2Lm", "sha256" + "Zp4!xQ"):
        s = f"{PW}={v}"
        r = redact(s, salt=SALT)
        assert r.count >= 1 and v not in r.text, (s, r.text)
