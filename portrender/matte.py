"""Transparency for models that cannot render it (2026-12-12).

FLUX (the `--draft` model) has no `background` parameter, so OpenRouter drops it and
the prompt's "isolated on a transparent background" is drawn literally: a painted grey
checkerboard. That draft cannot be keyed out, and it misleads review (Tinker's Critic
flagged it as `fake_transparency` on the first live run).

The fix, for a model not known to support alpha:
  1. **prompt**: every "transparent background" phrase becomes a flat chroma-green
     matte (#00B140), plus a line forbidding a checkerboard and that green in the art;
  2. **key**: if ImageMagick's `convert` is present, the green matte is flood-filled to
     alpha from the border (so only background connected to the edge goes), then any
     remaining pure-matte pixels (enclosed gaps, e.g. between an arm and a body) at a
     tighter fuzz. Without ImageMagick the image stays on green, which still reviews
     honestly, and the manifest says so.

Models known to render true alpha (OpenAI gpt-image, Seedream) are untouched. Stdlib
only; ImageMagick is optional, like Pillow for thumbnails.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, Optional

MATTE = "#00B140"
ALPHA_MODELS = ("gpt-image", "chatgpt-image", "openai/", "bytedance-seed/seedream")
# "transparent" tied to a background, in any of the ways prompts say it:
# "isolated on a transparent background", "Background: fully transparent", "on transparent".
_T = r"(?:fully\s+|completely\s+|totally\s+|100%\s+)?transparen(?:t|cy)\b"
_PHRASE = re.compile(rf"\b(?:background|backdrop)\b[^.\n]{{0,40}}?{_T}|{_T}[^.\n]{{0,40}}?\b(?:background|backdrop)\b"
                     rf"|\bon\s+(?:a\s+)?transparen(?:t|cy)\b", re.I)
_WORD = re.compile(_T, re.I)
LINE = (f"Background: one flat, perfectly uniform chroma-green {MATTE} filling the canvas edge to edge. "
        "No checkerboard, no pattern, no texture, no gradient, no shadow on it. "
        f"Never use that green ({MATTE}) anywhere in the artwork itself.")


def supports_alpha(model: str) -> bool:
    m = (model or "").lower()
    return any(m.startswith(p) or p in m for p in ALPHA_MODELS)


def wants_alpha(background: Optional[str], prompt: str) -> bool:
    return background == "transparent" or bool(_PHRASE.search(prompt or ""))


def needed(model: str, background: Optional[str], prompt: str) -> bool:
    return wants_alpha(background, prompt) and not supports_alpha(model)


def matte_prompt(prompt: str) -> str:
    """The prompt as sent to a no-alpha model."""
    out = _PHRASE.sub(lambda m: _WORD.sub(f"flat chroma-green ({MATTE})", m.group(0)), prompt or "")
    return out.rstrip() + "\n" + LINE


def key(path: Path, fuzz_edge: int = 22, fuzz_all: int = 12, timeout: float = 60.0) -> bool:
    """Replace the matte with alpha in place. False (image untouched) if it cannot."""
    exe = shutil.which("convert") or shutil.which("magick")
    if not exe:
        return False
    tmp = path.with_suffix(".keyed" + path.suffix)
    cmd = [exe, str(path), "-alpha", "set", "-bordercolor", MATTE, "-border", "1",
           "-fuzz", f"{fuzz_edge}%", "-fill", "none", "-floodfill", "+0+0", MATTE,
           "-shave", "1x1", "-fuzz", f"{fuzz_all}%", "-transparent", MATTE, f"PNG32:{tmp}"]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        tmp.unlink(missing_ok=True)
        return False
    if p.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
        tmp.unlink(missing_ok=True)
        return False
    tmp.replace(path)
    return True


def record(keyed: int, total: int) -> Dict[str, object]:
    return {"color": MATTE, "keyed": keyed, "of": total,
            "note": "rendered on a chroma matte (model has no alpha) and keyed to transparency"
                    if keyed == total else
                    "rendered on a chroma matte (model has no alpha); ImageMagick missing or failed, "
                    "so some images are still on green"}
