"""書いた後の決まりの点検（oc/writecheck.py・2026-11-28 オーナー「ハーネスとして取り込めない？」）。"""
from __future__ import annotations

from laps.oc import tools as octools
from laps.oc import writecheck as wc


def test_screen_rules():
    css = (".a{ transition: all .2s; width:100vw; font-family: Inter, sans-serif; }\n"
           ".b{ background: linear-gradient(90deg, #7c3aed, #2563eb); }\n"
           ".c:focus{ outline: none; }\n@keyframes x{ from{opacity:0} to{opacity:1} }\n")
    got = "\n".join(wc.design("ui/app.css", css))
    for want in ("transition: all", "100vw", "Inter", "purple", "focus outline", "prefers-reduced-motion"):
        assert want in got, want
    clean = (".a{ transition: opacity .2s; color: var(--ink); }\n.a:focus-visible{ outline:2px solid var(--ring); }\n"
             ".b{ background: linear-gradient(90deg, var(--red), transparent); }\n")
    assert wc.design("ui/app.css", clean) == []
    assert wc.design("src/main.py", css) == [], "画面でないファイルは見ない"


def test_tailwind_and_html():
    tsx = '<div className="transition-all bg-gradient-to-r from-purple-500 to-blue-500 outline-none" />'
    got = "\n".join(wc.design("App.tsx", tsx))
    assert "transition: all" in got and "purple" in got and "focus outline" in got
    assert any("lang" in x for x in wc.design("index.html", "<html><body>こんにちは</body></html>"))
    assert not any("lang" in x for x in wc.design("index.html", '<html lang="ja"><body></body></html>'))


def test_windows_scripts(tmp_path):
    p = tmp_path / "run.ps1"
    p.write_bytes("Write-Host 'こんにちは'\n".encode("utf-8"))
    assert wc.windows_scripts(str(p), p.read_text(encoding="utf-8"))
    p.write_bytes(b"\xef\xbb\xbf" + "Write-Host 'こんにちは'\n".encode("utf-8"))
    assert wc.windows_scripts(str(p), "Write-Host 'こんにちは'\n") == []
    assert wc.windows_scripts(str(tmp_path / "a.ps1"), "Write-Host 'hi'\n") == []
    assert wc.windows_scripts(str(tmp_path / "a.bat"), "echo こんにちは\n")


def test_dockerfile():
    got = wc.dockerfile("Dockerfile", "FROM python\nRUN pip install x\n")
    assert any("pinned" in x for x in got) and any("USER" in x for x in got)
    ok = "FROM python:3.12-slim AS build\nRUN x\nFROM build\nUSER app\n"
    assert wc.dockerfile("Dockerfile", ok) == []


def test_it_reaches_the_tool_result(tmp_path, monkeypatch):
    monkeypatch.delenv("LAPS_WRITE_CHECK", raising=False)
    p = tmp_path / "a.css"
    text = ".a{ transition: all 1s; }\n"
    p.write_text(text)
    assert "transition: all" in octools._syntax_note(str(p), text)
    monkeypatch.setenv("LAPS_WRITE_CHECK", "0")
    assert "transition: all" not in octools._syntax_note(str(p), text)


def test_game_ui_checks():
    tscn = ("[gd_scene format=3]\n[node name=\"Menu\" type=\"Control\"]\nlayout_mode = 0\n[node name=\"A\" type=\"Button\" parent=\".\"]\n"
            "layout_mode = 0\ntheme_override_colors/font_color = Color(1,0,0,1)\ntheme_override_font_sizes/font_size = 12\n"
            "[node name=\"B\" type=\"Button\" parent=\".\"]\nlayout_mode = 0\ntheme_override_colors/font_color = Color(1,0,0,1)\n"
            "theme_override_fonts/font = ExtResource(\"1\")\n")
    got = "\n".join(wc.game_ui("ui/menu.tscn", tscn))
    assert "absolute position" in got and "Theme resource" in got and "under 16 px" in got
    good = "[gd_scene format=3]\n[node name=\"Menu\" type=\"VBoxContainer\"]\nlayout_mode = 2\n"
    assert wc.game_ui("ui/menu.tscn", good) == []
    uxml = '<ui:UXML>' + '<ui:Button style="color: red;" />' * 3 + '</ui:UXML>'
    assert wc.game_ui("Assets/menu.uxml", uxml.replace("/>", "/>\n"))
    assert any("transition: all" in x for x in wc.design("Assets/menu.uss", ".b { transition: all 0.2s; }"))
