"""Word-by-word highlighted captions as an ASS subtitle file.

The layout rules here mirror `CaptionLayer` (web/src/components/CaptionLayer.tsx and
remotion/src/CaptionLayer.jsx) so the fast FFmpeg render looks like the dashboard preview:

- `font_size` is in px on the frame's short side (1080 in every orientation).
- The caption block is 92% of the frame wide, centred on `pos_x`% (default 50), with its
  top / middle / bottom edge at `pos_y`% (defaults 18 / 50 / 70 for top / middle / bottom).
"""

import math
import re
import struct
from functools import lru_cache
from pathlib import Path

from .models import Word

CHUNK_END = (".", "?", "!", ",")
HOLD_AFTER_LAST_WORD = 0.3   # seconds a caption may linger after its last word
WHITE = "FFFFFF"

DEFAULT_CHARACTERS = 10      # same default as the Caption Studio
DEFAULT_WORDS_PER_CAPTION = 3
BLOCK_WIDTH = 0.92           # caption block width as a fraction of frame width
DEFAULT_POS_Y = {"top": 18.0, "middle": 50.0, "bottom": 70.0}
FONTS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
SYSTEM_FONTS_DIR = Path("C:/Windows/Fonts")
SYSTEM_FONT_FILES = {"arial black": "ariblk.ttf", "impact": "impact.ttf", "arial": "arialbd.ttf"}


def caption_grouping(style: dict | None) -> tuple[int, int]:
    """(max_words, max_chars) per caption, the same formula as the dashboard preview."""
    s = style or {}
    max_chars = int(s.get("characters") or DEFAULT_CHARACTERS)
    per_cap = int(s.get("words_per_caption") or DEFAULT_WORDS_PER_CAPTION)
    return max(per_cap, math.ceil(max_chars / 3.5)), max_chars


def chunk_words(
    words: list[Word], max_words: int = 3, max_chars: int = 18, gap: float = 0.4
) -> list[list[Word]]:
    """Group words into short on-screen captions."""
    chunks: list[list[Word]] = []
    current: list[Word] = []
    for word in words:
        if current:
            length = sum(len(w.text) for w in current) + len(current) + len(word.text)
            full = len(current) >= max_words or length > max_chars
            ended = current[-1].text.endswith(CHUNK_END)
            paused = word.start - current[-1].end > gap
            if full or ended or paused:
                chunks.append(current)
                current = []
        current.append(word)
    if current:
        chunks.append(current)
    return chunks


def timed_chunks(
    words: list[Word], max_words: int = 3, uppercase: bool = True, max_chars: int = 18
) -> list[dict]:
    """Captions with their on-screen times, shared by both renderers.

    Each is {"start", "end", "words": [{"text", "start", "end"}]}. A caption stays
    up briefly after its last word, but never into the next caption.
    """
    chunks = chunk_words(words, max_words=max_words, max_chars=max_chars)
    out = []
    for index, chunk in enumerate(chunks):
        end = chunk[-1].end + HOLD_AFTER_LAST_WORD
        if index + 1 < len(chunks):
            end = min(end, chunks[index + 1][0].start)
        end = max(end, chunk[-1].end)
        out.append({
            "start": round(chunk[0].start, 3),
            "end": round(end, 3),
            "words": [
                {
                    "text": _clean(w.text, uppercase=uppercase),
                    "start": round(w.start, 3),
                    "end": round(w.end, 3),
                }
                for w in chunk
            ],
        })
    return out


def ass_time(t: float) -> str:
    cs = max(0, round(t * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _clean(text: str, uppercase: bool = True) -> str:
    cleaned = re.sub(r"[{}\\\r\n]", "", text)
    if uppercase:
        cleaned = cleaned.upper()
    # Strip trailing commas/periods (keep ? and ! for punchiness, and keep decimals/abbrevs).
    return re.sub(r"[,.]+$", "", cleaned) or cleaned


def _bgr(rrggbb: str) -> str:
    rrggbb = str(rrggbb).strip().lstrip("#").upper()
    if len(rrggbb) == 3:
        rrggbb = "".join(c * 2 for c in rrggbb)
    rrggbb = rrggbb[:6].ljust(6, "0")
    return rrggbb[4:6] + rrggbb[2:4] + rrggbb[0:2]


def _font_file(font: str) -> Path | None:
    stem = font.replace(" ", "")
    for weight in ("800", "700", "900", "400"):
        p = FONTS_DIR / f"{stem}-{weight}.ttf"
        if p.is_file():
            return p
    hits = sorted(FONTS_DIR.glob(f"{stem}-*.ttf")) if FONTS_DIR.is_dir() else []
    if hits:
        return hits[0]
    sys_name = SYSTEM_FONT_FILES.get(font.lower())
    if sys_name and (SYSTEM_FONTS_DIR / sys_name).is_file():
        return SYSTEM_FONTS_DIR / sys_name
    return None


def _has_bold(font: str) -> bool:
    """True unless the bundled font exists only in weights below 700."""
    stem = font.replace(" ", "")
    weights = [
        int(p.stem.rsplit("-", 1)[-1])
        for p in (FONTS_DIR.glob(f"{stem}-*.ttf") if FONTS_DIR.is_dir() else [])
        if p.stem.rsplit("-", 1)[-1].isdigit()
    ]
    return not weights or max(weights) >= 700


@lru_cache(maxsize=64)
def ass_size_factor(font: str) -> float:
    """How much bigger the ASS `Fontsize` must be to match a CSS `font-size`.

    CSS sizes text by the em square; libass (like VSFilter) sizes it by the full
    line height usWinAscent + usWinDescent. Reads both from the font file; 1.0 if unknown.
    """
    path = _font_file(font)
    if path is None:
        return 1.0
    try:
        data = path.read_bytes()
        num_tables = struct.unpack(">H", data[4:6])[0]
        tables = {}
        for k in range(num_tables):
            rec = data[12 + 16 * k: 28 + 16 * k]
            tag = rec[:4].decode("latin-1")
            offset, _length = struct.unpack(">II", rec[8:16])
            tables[tag] = offset
        units_per_em = struct.unpack(">H", data[tables["head"] + 18: tables["head"] + 20])[0]
        os2 = tables["OS/2"]
        win_ascent, win_descent = struct.unpack(">HH", data[os2 + 74: os2 + 78])
        if units_per_em and win_ascent + win_descent:
            return max(0.8, min(2.0, (win_ascent + win_descent) / units_per_em))
    except (OSError, KeyError, struct.error, IndexError):
        pass
    return 1.0


def build_ass(
    words: list[Word],
    width: int = 1080,
    height: int = 1920,
    font: str = "Arial Black",
    font_size: int = 88,
    highlight: str = "FFE500",
    style: dict | None = None,
) -> str:
    """Return the text of an .ass file: captions with active word highlighted."""
    s = style or {}
    font = s.get("font") or font
    font_px = float(s.get("font_size") or font_size) * min(width, height) / 1080.0
    highlight = s.get("highlight") or s.get("color2") or highlight
    color1 = s.get("color1") or WHITE
    highlight_type = str(s.get("highlight_type") or "color").lower()
    uppercase = s.get("uppercase", True) is not False
    valign = str(s.get("valign") or s.get("position") or "bottom").lower()
    if valign not in DEFAULT_POS_Y:
        valign = "bottom"
    align = str(s.get("align") or "center").lower()
    bg_box = bool(s.get("bg_box", False))
    box_color = s.get("box_color") or "7C3AED"
    shadow_mode = str(s.get("shadow") or "soft").lower()
    max_words, max_chars = caption_grouping(s)

    # Single-line styles shrink long captions like the preview does.
    single_line = s.get("lines") == 1

    # Placement: same anchor maths as CaptionLayer.
    pos_x = float(s["pos_x"]) if s.get("pos_x") is not None else 50.0
    pos_y = float(s["pos_y"]) if s.get("pos_y") is not None else DEFAULT_POS_Y[valign]
    half = BLOCK_WIDTH * 50.0
    anchor_x_pct = {"left": pos_x - half, "right": pos_x + half}.get(align, pos_x)
    x = round(max(0.0, min(100.0, anchor_x_pct)) / 100.0 * width)
    y = round(max(0.0, min(100.0, pos_y)) / 100.0 * height)
    row = {"top": 7, "middle": 4, "bottom": 1}[valign]
    an = row + {"left": 0, "center": 1, "right": 2}.get(align, 1)
    # Wrapping width = the 92% block, centred on pos_x.
    margin_l = max(0, round((pos_x - half) / 100.0 * width))
    margin_r = max(0, round((100.0 - pos_x - half) / 100.0 * width))

    scale = min(width, height) / 1080.0
    # Outline: the preview draws a 1.5px (at 1080) 85%-opaque black stroke.
    outline = max(1.0, 1.5 * scale)
    outline_colour = "&H26000000"  # alpha 0x26 = 85% opaque black
    shadow = 0.0
    blur = 0.0
    if shadow_mode == "hard":
        shadow, blur = 3 * scale, 1.5 * scale
    elif shadow_mode == "soft":
        shadow, blur = 2 * scale, 3 * scale
    elif shadow_mode == "glow":
        outline, blur = 4 * scale, 8 * scale
        outline_colour = "&H00" + _bgr(highlight)
    if s.get("outline_color"):
        outline_colour = "&H00" + _bgr(s["outline_color"])
    if s.get("outline") is not None:
        outline = float(s["outline"]) * scale

    border_style = 1
    back_colour = "&H40000000"     # shadow colour, 75% opaque black
    if bg_box:
        # BorderStyle 3: an opaque box drawn in OutlineColour, padded by Outline.
        border_style = 3
        outline = 12 * scale
        outline_colour = "&H00" + _bgr(box_color)
        shadow, blur = 0.0, 0.0

    italic_val = -1 if s.get("italic") else 0
    angle = 2.5 if s.get("auto_rotation") else 0  # CSS rotate(-2.5deg) == ASS +2.5 (CCW)

    size_factor = ass_size_factor(font)
    ass_size = round(font_px * size_factor)

    on = "{\\c&H" + _bgr(highlight) + "&}"
    off = "{\\c&H" + _bgr(color1) + "&}"
    if highlight_type == "none":
        on = off = ""

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,{font},{ass_size},&H00{_bgr(color1)},&H00FFFFFF,{outline_colour},{back_colour},"
        f"-1,{italic_val},0,0,100,100,0,{angle},{border_style},{outline:.1f},{shadow:.1f},"
        f"{an},{margin_l},{margin_r},0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    # \b800 matches the preview's font-weight 800, but only when the font really has a
    # bold cut: libass fakes bold for single-weight fonts (Bebas Neue, scripts) while the
    # browser renders them as-is. \pos pins the anchor like CSS.
    weight = "\\b800" if _has_bold(font) else "\\b0"
    lead = f"{{\\an{an}\\pos({x},{y}){weight}" + (f"\\blur{blur:.1f}" if blur else "") + "}"

    for chunk in timed_chunks(words, max_words=max_words, uppercase=uppercase, max_chars=max_chars):
        shown = chunk["words"]
        texts = [w["text"] for w in shown]
        size_tag = ""
        if single_line:
            total = sum(len(t) for t in texts)
            if total > 12:
                size_tag = f"{{\\fs{round(ass_size * max(0.38, 14 / total))}}}"

        for j, word in enumerate(shown):
            start = word["start"]
            end = shown[j + 1]["start"] if j + 1 < len(shown) else chunk["end"]
            if ass_time(end) == ass_time(start):
                continue
            parts = [on + t + off if k == j else t for k, t in enumerate(texts)]
            lines.append(
                f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Cap,,0,0,0,,"
                f"{lead}{size_tag}{' '.join(parts)}"
            )
    return "\n".join(lines) + "\n"


def preferred_renderer(style: dict | None) -> str:
    """Return 'remotion' if style requires rich React features, else 'ffmpeg'."""
    if not style:
        return "ffmpeg"
    ht = str(style.get("highlight_type") or "color").lower()
    if ht in ("box", "glow", "underline", "scale"):
        return "remotion"
    lines = style.get("lines")
    if isinstance(lines, list) and len(lines) > 1:
        return "remotion"
    if style.get("badgeContainer"):
        return "remotion"
    return "ffmpeg"
