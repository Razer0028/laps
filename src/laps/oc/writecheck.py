"""書いた後の決まりの点検（2026-11-28 オーナー「Skill というよりハーネスとして取り込めない？」→「それで進めて。その他ツールとか関連物も
ハーネスに取り込んだほうがいいものがないか調べて取り込んで」）。

同梱のスキル（oc/skills/）の決まりのうち、ファイルの種類で当てられて、機械で判定できる物だけをここで見る。書き込みは止めない。
結果は oc/tools.py の _syntax_note が書いた後の診断に足す（モデルは道具の結果で受け取る）。

  画面（design スキル）  html・css・jsx・tsx・vue・svelte など: transition: all／幅などを動かす／フォーカスの印を消したまま／
                         100vw／紫から青のグラデーション／Inter／動きがあるのに reduced-motion が無い／html の lang
  PowerShell（windows-admin）  .ps1・.psm1 に日本語などがあるのに BOM が無い（Windows PowerShell 5.1 は ANSI と読んで化ける）
  バッチ（windows-admin）  .bat・.cmd に日本語などがある（cmd は OEM の文字コードで読む）
  Dockerfile（docker）  FROM の版が無い・latest／USER が無い（root で動く）
  ゲームの画面（2026-11-28）  Godot の .tscn: 数値の位置・ノードごとの上書き・小さすぎる字／Unity の .uxml: 書き込みのスタイル
                         （.uss と Textual の .tcss は画面の決まりで見る）。Unreal の UMG はバイナリで見ない

★誤検知を増やさない: 1 ファイルで同じ種類は 1 行にまとめ、行番号は最初の 3 つまで。色の直書きのように既存の大きなファイルで
  毎回大量に出る物は見ない（決まりは design スキルの本文で渡す）。
"""
from __future__ import annotations

import colorsys
import os
import re

UI_EXT = re.compile(r"\.(html?|css|scss|sass|less|jsx|tsx|vue|svelte|astro|tcss|uss)$", re.I)   # CSS の形の物（Textual の .tcss・Unity の .uss も）
_MAX_LINES = 3


def _lines(text: str, rx: re.Pattern) -> list[int]:
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        if rx.search(line):
            out.append(i)
            if len(out) >= _MAX_LINES + 1:
                break
    return out


def _at(lines: list[int]) -> str:
    shown = ", ".join(str(n) for n in lines[:_MAX_LINES])
    return f"line {shown}" + (" …" if len(lines) > _MAX_LINES else "")


_HEX = re.compile(r"#([0-9a-f]{6}|[0-9a-f]{3})\b", re.I)


def _purple(hexs: str) -> bool:
    h = hexs.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    return sat > 0.35 and 0.2 < light < 0.85 and 0.66 <= hue <= 0.86      # 藍〜紫


_GRAD = re.compile(r"(linear|radial|conic)-gradient\(([^;]*)", re.I)
_PURPLE_WORD = re.compile(r"\b(purple|violet|indigo|fuchsia)\b", re.I)
_TW_PURPLE = re.compile(r"\bfrom-(purple|violet|indigo|fuchsia)-\d+\b.*\bto-(blue|indigo|violet|purple|sky|cyan)-\d+\b")


def _purple_gradients(text: str) -> list[int]:
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        hit = False
        for m in _GRAD.finditer(line):
            body = m.group(2)
            if _PURPLE_WORD.search(body) or any(_purple(x.group(0)) for x in _HEX.finditer(body)):
                hit = True
        if hit or _TW_PURPLE.search(line):
            out.append(i)
    return out


def design(path: str, text: str) -> list[str]:
    if not UI_EXT.search(path):
        return []
    items: list[str] = []
    rules = [
        (re.compile(r"transition\s*:\s*all\b|transition-property\s*:\s*all\b|\btransition-all\b"),
         "`transition: all` (list the properties; animate only transform and opacity)"),
        (re.compile(r"transition(-property)?\s*:[^;{}]*\b(width|height|top|left)\b"),
         "animates width/height/top/left (use transform or opacity)"),
        (re.compile(r"\b100vw\b|w-screen\b"), "`100vw` width (overflows by the scrollbar; use 100% with padding)"),
        (re.compile(r"font-family\s*:[^;]*\bInter\b|font-\['?Inter|\"Inter\"|'Inter'"),
         "Inter font (use the project's fonts; add a Japanese face for Japanese)"),
        (re.compile(r"(html|body)\s*\{[^}]*overflow-x\s*:\s*hidden"), "`overflow-x: hidden` on html/body (use clip)"),
    ]
    for rx, what in rules:
        hit = _lines(text, rx)
        if hit:
            items.append(f"Design rule: {what} — {_at(hit)}")
    pg = _purple_gradients(text)
    if pg:
        items.append(f"Design rule: purple/indigo gradient (looks templated; use the project's colour variables) — {_at(pg)}")
    no_outline = _lines(text, re.compile(r"outline\s*:\s*(none|0)\b|\boutline-none\b"))
    if no_outline and not re.search(r":focus-visible|focus-visible:", text):
        items.append("Design rule: the focus outline is removed and nothing in this file adds a :focus-visible style — "
                     + _at(no_outline))
    if re.search(r"@keyframes|\banimation\s*:|\banimate-", text) and not re.search(r"prefers-reduced-motion|motion-reduce|motion-safe", text):
        items.append("Design rule: animation without a prefers-reduced-motion fallback in this file")
    if path.lower().endswith((".html", ".htm")) and re.search(r"<html\b", text, re.I) and not re.search(r"<html\b[^>]*\blang=", text, re.I):
        items.append("Design rule: <html> has no lang attribute (use lang=\"ja\" for Japanese screens)")
    return items


_NON_ASCII = re.compile(r"[^\x00-\x7f]")


def windows_scripts(path: str, text: str) -> list[str]:
    p = path.lower()
    if p.endswith((".ps1", ".psm1", ".psd1")) and _NON_ASCII.search(text):
        try:
            with open(path, "rb") as fh:
                head = fh.read(3)
        except OSError:
            head = b""
        if not head.startswith(b"\xef\xbb\xbf"):
            return ["Encoding: this PowerShell script has non-ASCII text but no UTF-8 BOM. Windows PowerShell 5.1 reads it as the "
                    "ANSI code page and garbles it. Keep it ASCII-only, or save it as UTF-8 with BOM."]
    if p.endswith((".bat", ".cmd")) and _NON_ASCII.search(text):
        return ["Encoding: this batch file has non-ASCII text. cmd reads it in the console's OEM code page (CP932 on Japanese "
                "Windows), so UTF-8 text is garbled. Keep it ASCII-only or move the text into a PowerShell script."]
    return []


def dockerfile(path: str, text: str) -> list[str]:
    name = os.path.basename(path).lower()
    if not (name == "dockerfile" or name.startswith("dockerfile.") or name.endswith(".dockerfile")):
        return []
    items = []
    stages = set()
    for i, line in enumerate(text.splitlines(), 1):
        m = re.match(r"\s*FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?", line, re.I)
        if not m:
            continue
        image = m.group(1)
        if m.group(2):
            stages.add(m.group(2).lower())
        if image.lower() in stages or image.lower() == "scratch" or "$" in image or "@sha256:" in image:
            continue
        tag = image.rsplit("/", 1)[-1]
        if ":" not in tag or tag.endswith(":latest"):
            items.append(f"Dockerfile: `FROM {image}` has no pinned version (line {i}); pin a tag so builds repeat")
    if re.search(r"^\s*FROM\s", text, re.I | re.M) and not re.search(r"^\s*USER\s+(?!root\b|0\b)\S", text, re.I | re.M):
        items.append("Dockerfile: no USER other than root; the container runs as root (add a non-root USER for the final stage)")
    return items


def game_ui(path: str, text: str) -> list[str]:
    """ゲームの画面（2026-11-28 オーナー「Godot とか Unity, Unreal のデザインとかもできます？」）。
    Godot の .tscn: 位置を数値で決めた部品・ノードごとの色や字の上書き・小さすぎる字。Unity の .uxml: 書き込みのスタイル。
    ★Unreal の UMG はバイナリで読めないので見ない（決まりは依頼の時に渡す）。"""
    p = path.lower()
    items: list[str] = []
    if p.endswith(".tscn") and "[node" in text:
        absolute = _lines(text, re.compile(r"^\s*layout_mode\s*=\s*0\s*$"))
        if len(absolute) >= 3:
            items.append("Game UI: Control nodes are placed by absolute position (layout_mode = 0); use Containers or anchors "
                         "so the UI scales from 1280x800 to 4K — " + _at(absolute))
        over = _lines(text, re.compile(r"^\s*theme_override_(colors|fonts|font_sizes|styles)/"))
        if len(over) >= 3:
            items.append("Game UI: colours, fonts or styles are overridden per node; put them in one Theme resource set on "
                         "the root — " + _at(over))
        small = []
        for i, line in enumerate(text.splitlines(), 1):
            m = re.match(r"\s*theme_override_font_sizes/font_size\s*=\s*(\d+)", line)
            if m and int(m.group(1)) < 16:
                small.append(i)
        if small:
            items.append("Game UI: font size under 16 px; at a 1080p base resolution body text should be 24 px or more — "
                         + _at(small))
    if p.endswith(".uxml"):
        inline = _lines(text, re.compile(r"\bstyle\s*=\s*\""))
        if len(inline) >= 3:
            items.append("Game UI: inline style attributes in UXML; move them to a USS file with variables — " + _at(inline))
    return items


def diagnose(path: str, text: str) -> list[str]:
    out: list[str] = []
    for fn in (design, game_ui, windows_scripts, dockerfile):
        try:
            out += fn(path, text)
        except Exception:  # noqa: BLE001 — 点検の不具合で書いた後の結果を壊さない
            pass
    return out
