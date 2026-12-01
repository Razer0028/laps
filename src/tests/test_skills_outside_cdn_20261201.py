"""★2026-12-01 外のスキルの置き場所（走行の記録で「no SKILL.md found」が 7 回・開発機 からは同じ名前が全部読めた）。

利用者の機械で GitHub の木の API（認証なしで 60 回/時）が使えないと、決まった浅い場所しか試さず、skill/<n>・plugins/<x>/skills/<n>
のような深い所を読めなかった。jsDelivr のファイル一覧で探し直す。名前の大文字小文字だけの違いも拾う。
"""
from __future__ import annotations

import json

from laps.oc import skilltool as S


class _Resp:
    def __init__(self, b: bytes):
        self._b = b

    def read(self, n: int = -1) -> bytes:
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _no_cache(monkeypatch):
    store: dict = {}
    monkeypatch.setattr(S, "_cache_load", lambda: store)
    monkeypatch.setattr(S, "_cache_save", lambda c: None)


def test_tree_falls_back_to_jsdelivr(monkeypatch):
    _no_cache(monkeypatch)
    seen = []

    def urlopen(req, timeout=0):
        url = req.full_url
        seen.append(url)
        if "api.github.com" in url:
            raise OSError("403 rate limit exceeded")
        if "data.jsdelivr.com" in url:
            return _Resp(json.dumps({"files": [{"name": "/README.md"}, {"name": "/skill/godot/SKILL.md"},
                                               {"name": "/skill/other/SKILL.md"}]}).encode())
        if url.endswith("/HEAD/skill/godot/SKILL.md"):
            return _Resp(b"---\nname: godot\n---\n# Godot\nUse scenes.")
        raise OSError("404")
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    r = S._outside_read("someone/godot-skill@godot")
    assert r.ok and "Use scenes." in str(r) and "skill/godot/SKILL.md" in str(r)
    assert any("data.jsdelivr.com/v1/packages/gh/someone/godot-skill@HEAD" in u for u in seen)


def test_github_tree_is_used_first(monkeypatch):
    _no_cache(monkeypatch)
    seen = []

    def urlopen(req, timeout=0):
        seen.append(req.full_url)
        if "api.github.com" in req.full_url:
            return _Resp(json.dumps({"tree": [{"path": "plugins/x/skills/deep/SKILL.md"}]}).encode())
        raise OSError("404")
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    assert S._gh_tree("a", "b") == ["plugins/x/skills/deep/SKILL.md"]
    assert not any("jsdelivr" in u for u in seen)


def test_name_case_difference(monkeypatch):
    monkeypatch.setattr(S, "_gh_tree", lambda o, r: ["skills/Character-Design-Sheet/SKILL.md"])

    def urlopen(req, timeout=0):
        if req.full_url.endswith("/HEAD/skills/Character-Design-Sheet/SKILL.md"):
            return _Resp(b"# Sheet\nDraw turnarounds.")
        raise OSError("404")
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    r = S._outside_read("o/r@character-design-sheet")
    assert r.ok and "Draw turnarounds." in str(r)


def test_both_lists_fail_still_tries_fixed_places(monkeypatch):
    _no_cache(monkeypatch)

    def urlopen(req, timeout=0):
        if "api.github.com" in req.full_url or "jsdelivr" in req.full_url:
            raise OSError("offline")
        if req.full_url.endswith("/main/skills/plain/SKILL.md"):
            return _Resp(b"# Plain\nok.")
        raise OSError("404")
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    r = S._outside_read("o/r@plain")
    assert r.ok and "ok." in str(r)


def test_truncated_tree_also_asks_jsdelivr(monkeypatch):
    _no_cache(monkeypatch)

    def urlopen(req, timeout=0):
        if "api.github.com" in req.full_url:
            return _Resp(json.dumps({"tree": [{"path": "a/SKILL.md"}], "truncated": True}).encode())
        if "data.jsdelivr.com" in req.full_url:
            return _Resp(json.dumps({"files": [{"name": "/a/SKILL.md"}, {"name": "/deep/x/SKILL.md"}]}).encode())
        raise OSError("404")
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    assert S._gh_tree("big", "repo") == ["a/SKILL.md", "deep/x/SKILL.md"]


def test_rate_limited_github_falls_back(monkeypatch):
    import urllib.error
    _no_cache(monkeypatch)

    def urlopen(req, timeout=0):
        if "api.github.com" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 403, "rate limit exceeded", {}, None)
        if "data.jsdelivr.com" in req.full_url:
            return _Resp(json.dumps({"files": [{"name": "/s/k/SKILL.md"}]}).encode())
        raise OSError("404")
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    assert S._gh_tree("o", "r") == ["s/k/SKILL.md"]
