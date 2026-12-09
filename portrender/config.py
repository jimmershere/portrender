"""Paths, environment and defaults.

Everything is resolved relative to the repo root (the directory holding
``pyproject.toml``), so the same checkout works at ``/app/portrender`` on
pop-os and on quasimodo without any per-host path.

Secrets are never written by this package. ``OPENAI_API_KEY`` is read from the
process environment first; if absent, the ``.env``-style files listed in
``PORTRENDER_ENV_FILES`` are read (default: ``./.env`` then
``/app/tee-empire/.env`` — the key already lives there for clemtock as well).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(os.environ.get("PORTRENDER_HOME") or Path(__file__).resolve().parents[1])
DATA_DIR = Path(os.environ.get("PORTRENDER_DATA") or ROOT / "data")
RENDERS_DIR = DATA_DIR / "renders"
JOBS_DIR = DATA_DIR / "jobs"
REFS_DIR = DATA_DIR / "refs"
TEMPLATES_DIR = ROOT / "prompts" / "templates"
BRANDS_DIR = ROOT / "brands"
WEB_DIR = Path(__file__).resolve().parent / "web"

# Model names verified against the OpenAI Images API reference on 2026-09-21.
# Prices are NOT verified — see docs/DESIGN.md "Cost". Override in .env.
# PR-1, answered 2026-09-23: "set the default quality to high, and whatever high
# quality model should pair with it. we have plenty of credits and buffer."
#
# All seven KNOWN_MODELS were confirmed present on the account on 2026-09-23 via
# GET /v1/models. The 2.5 family is the newest (…-2026-09-08). CLAUDE.md records
# sunburst as the editing-precision variant, so flare is its generation counterpart
# and is the house default for `render`; sunburst is the default for `edit`.
#
# ASSUMED, NOT MEASURED: that flare beats gpt-image-2 for generation quality. There
# are no credits on the account, so nothing has been rendered to compare. Revisit
# alongside PRICE_TABLE after the first real invoice.
DEFAULT_MODEL = os.environ.get("PORTRENDER_MODEL", "gpt-image-2.5-flare")
DEFAULT_EDIT_MODEL = os.environ.get("PORTRENDER_EDIT_MODEL", "gpt-image-2.5-sunburst")
KNOWN_MODELS = [
    "gpt-image-2",
    "gpt-image-2.5-sunburst",
    "gpt-image-2.5-flare",
    "gpt-image-1.5",
    "gpt-image-1",
    "gpt-image-1-mini",
    "chatgpt-image-latest",
]


def _known_models() -> List[str]:
    return KNOWN_MODELS + [m for m in OPENROUTER_MODELS if m not in KNOWN_MODELS]

# OpenRouter backend (2026-12-08). Any model slug with a "/" routes through
# openrouter_images; names without one still go to the OpenAI Images API direct.
# Prices below are OpenRouter's published per-output-image list prices read from
# GET /api/v1/images/models/<id>/endpoints on 2026-12-08 ("~" = token-billed,
# estimated). They gate the pre-flight cap only; the manifest records the real
# usage.cost OpenRouter returns.
OPENROUTER_MODELS: Dict[str, str] = {
    "black-forest-labs/flux-3-1-image": "draft tier: $0.0075 low-1K / $0.015 high-1K; edits, 10 refs",
    "black-forest-labs/flux-3-image-klein": "$0.009 at 1K; fast, edits",
    "recraft/recraft-v4.1-flash": "$0.007; text-to-image only",
    "bytedance-seed/seedream-5-5": "$0.02 (1K) / $0.035 hi-res; transparent bg, 10 refs",
    "qwen/qwen-image-3-pro": "$0.04 (1K) / $0.075 (2K); best small-text rendering; +$0.003 per INPUT ref",
    "google/gemini-nano-banana-3": "~$0.04 at 1K (token-billed); 14 refs; strong character consistency",
    "recraft/recraft-v4.1-vector": "$0.08; SVG output — print-ready merch line art",
    "openai/gpt-image-2.6-flare": "~$0.13-0.19 high 1024 (token-billed); same family as the house default",
    "openai/gpt-image-2.6-sunburst": "~$0.13-0.19 high 1024 (token-billed); edit precision",
    "openai/gpt-image-2.5-flare": "~$0.13-0.19 high 1024 (token-billed); the current house default, via OpenRouter",
}
OPENROUTER_PRICE: Dict[str, float] = {
    "black-forest-labs/flux-3-1-image|low": 0.0075,
    "black-forest-labs/flux-3-1-image": 0.015,
    "black-forest-labs/flux-3-image-klein": 0.009,
    "recraft/recraft-v4.1-flash": 0.007,
    "bytedance-seed/seedream-5-5": 0.035,
    "qwen/qwen-image-3-pro": 0.075,
    "google/gemini-nano-banana-3": 0.05,
    "recraft/recraft-v4.1-vector": 0.08,
    "openai/*": 0.20,
    "*": 0.20,
}
# `render --draft`: cheapest acceptable-looking model for exploring a prompt.
DRAFT_MODEL = os.environ.get("PORTRENDER_DRAFT_MODEL", "black-forest-labs/flux-3-1-image")
DRAFT_QUALITY = os.environ.get("PORTRENDER_DRAFT_QUALITY", "low")
# Hard per-job ceiling for OpenRouter jobs, checked before the job (estimate) and
# between images (real cost). Raise it per run with PORTRENDER_MAX_JOB_USD.
MAX_JOB_USD = float(os.environ.get("PORTRENDER_MAX_JOB_USD", "2.00"))
# Per-clip ceiling for OpenRouter video (2026-12-08). A 30 s talking head on HeyGen
# Avatar 6 Turbo is ~$1.50; raise per run with PORTRENDER_MAX_VIDEO_USD.
MAX_VIDEO_USD = float(os.environ.get("PORTRENDER_MAX_VIDEO_USD", "3.00"))
# Tinker's spend guard. If the file exists and says tripped, OpenRouter jobs refuse.
SPEND_GUARD_FILE = Path(os.environ.get("PORTRENDER_SPEND_GUARD",
                                       "/app/portwright-hub/data/spend-guard.json"))

DEFAULT_SIZE = os.environ.get("PORTRENDER_SIZE", "1024x1024")
DEFAULT_QUALITY = os.environ.get("PORTRENDER_QUALITY", "high")   # PR-1
DEFAULT_BACKGROUND = os.environ.get("PORTRENDER_BACKGROUND", "auto")
DEFAULT_FORMAT = os.environ.get("PORTRENDER_FORMAT", "png")
DEFAULT_N = int(os.environ.get("PORTRENDER_N", "2"))
QUALITIES = ["low", "medium", "high", "xhigh", "max", "auto"]
SIZES = ["1024x1024", "1536x1024", "1024x1536", "auto"]
BACKGROUNDS = ["auto", "transparent", "opaque"]

# Web UI / API
DEFAULT_HOST = os.environ.get("PORTRENDER_HOST", "127.0.0.1")
DEFAULT_PORT = int(os.environ.get("PORTRENDER_PORT", "3070"))


def iface_ipv4(name: str) -> str:
    """The global IPv4 address currently on interface ``name``.

    Why this exists: binding the review UI to ``0.0.0.0`` puts an
    unauthenticated service on *every* network the host is attached to, and
    quasimodo is attached to two -- the fleet LAN and the household wifi.
    Binding to a literal address instead breaks the fleet rule against
    hardcoding a LAN IP (that rule was written after a moved lease took Kodi
    down for three weeks). An interface name is the only identifier that is
    both specific and stable, so ``serve --iface enp2s0`` is the supported way
    to expose this UI.

    Raises OSError if the interface is absent or carries no IPv4. Callers must
    let that propagate -- failing to start is correct; falling back to
    ``0.0.0.0`` would silently restore the exposure this replaces.
    """
    import fcntl
    import socket
    import struct

    SIOCGIFADDR = 0x8915
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        packed = fcntl.ioctl(
            sock.fileno(), SIOCGIFADDR, struct.pack("256s", name.encode()[:15])
        )
    finally:
        sock.close()
    return socket.inet_ntoa(packed[20:24])

# Sibling ventures (all optional; probed at runtime, never required)
TEE_EMPIRE_DIR = Path(os.environ.get("TEE_EMPIRE_DIR", "/app/tee-empire"))
TEE_EMPIRE_INBOX = Path(os.environ.get("EMPIRE_INBOX") or TEE_EMPIRE_DIR / "inbox")
CLEMTOCK_DIR = Path(os.environ.get("CLEMTOCK_DIR", "/app/clemtock"))
CLEMTOCK_URL = os.environ.get("CLEMTOCK_URL", "http://127.0.0.1:3053")
AU2_DIR = Path(os.environ.get("AU2_DIR", "/app/AU2"))

ENV_FILES: List[Path] = [
    Path(p) for p in os.environ.get(
        "PORTRENDER_ENV_FILES", f"{ROOT / '.env'}:/app/tee-empire/.env"
    ).split(":") if p
]

# Rough per-image USD estimates used ONLY for the running total shown in the UI.
# STILL UNVERIFIED — these are placeholders, and the house default is now `high`,
# so the UI's spend counter reads ~3x what `medium` used to show. Correct this table
# (or set PORTRENDER_PRICE_JSON) from the first real invoice; PR-1 explicitly agreed
# that the default should then be re-decided from cost-per-acceptable-image rather
# than from the list price.
PRICE_TABLE: Dict[str, float] = {
    "default|low": 0.02,
    "default|medium": 0.07,
    "default|high": 0.19,
    "default|xhigh": 0.25,
    "default|max": 0.30,
    "default|auto": 0.07,
}


def _parse_env_file(path: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:]
        k, _, v = line.partition("=")
        k = k.strip()
        v = v.strip()
        if v[:1] in "\"'" and v[-1:] == v[:1] and len(v) >= 2:
            v = v[1:-1]
        else:
            v = v.split(" #", 1)[0].rstrip()
        if k:
            out[k] = v
    return out


def load_env(extra_files: Optional[List[Path]] = None) -> Dict[str, str]:
    """Populate os.environ from the env files (without overriding real env)."""
    loaded: Dict[str, str] = {}
    for f in list(extra_files or []) + ENV_FILES:
        for k, v in _parse_env_file(f).items():
            if k not in os.environ and v:
                os.environ[k] = v
                loaded[k] = str(f)
    return loaded


def api_key() -> Optional[str]:
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        load_env()
        key = os.environ.get("OPENAI_API_KEY")
    return key or None


def openrouter_key() -> Optional[str]:
    """OPENROUTER_API_KEY from env or PORTRENDER_ENV_FILES. Deliberately NOT read from
    the hub's .env: that file stores its OpenRouter key as OPENAI_API_KEY, and loading
    it here would shadow portrender's real OpenAI key."""
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        load_env()
        key = os.environ.get("OPENROUTER_API_KEY")
    return key or None


def key_for(model: str) -> Optional[str]:
    return openrouter_key() if "/" in (model or "") else api_key()


def key_name_for(model: str) -> str:
    return "OPENROUTER_API_KEY" if "/" in (model or "") else "OPENAI_API_KEY"


def spend_guard_refusal() -> Optional[str]:
    """Why Tinker's spend guard forbids cloud spend right now, or None.

    Only a guard that exists and reads tripped refuses. A missing file is not a
    refusal (portrender runs on quasimodo too, where the hub does not); the
    per-job cap still applies there."""
    import json
    try:
        st = json.loads(SPEND_GUARD_FILE.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return f"spend guard {SPEND_GUARD_FILE} is unreadable (fail closed)"
    if st.get("tripped"):
        return f"Tinker's spend guard is tripped ({st.get('trip_reason') or 'cap reached'})"
    return None


def price_for(model: str, quality: str) -> Optional[float]:
    if "/" in (model or ""):
        return (OPENROUTER_PRICE.get(f"{model}|{quality}") or OPENROUTER_PRICE.get(model)
                or (OPENROUTER_PRICE["openai/*"] if model.startswith("openai/") else None)
                or OPENROUTER_PRICE["*"])
    table = dict(PRICE_TABLE)
    raw = os.environ.get("PORTRENDER_PRICE_JSON")
    if raw:
        try:
            import json
            table.update(json.loads(raw))
        except Exception:
            pass
    return table.get(f"{model}|{quality}") or table.get(f"default|{quality}")


def ensure_dirs() -> None:
    for d in (DATA_DIR, RENDERS_DIR, JOBS_DIR, REFS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def describe() -> Dict[str, object]:
    """Non-secret snapshot for `portrender doctor` and the UI."""
    return {
        "root": str(ROOT),
        "data": str(DATA_DIR),
        "templates": str(TEMPLATES_DIR),
        "brands": str(BRANDS_DIR),
        "model": DEFAULT_MODEL,
        "edit_model": DEFAULT_EDIT_MODEL,
        "known_models": _known_models(),
        "size": DEFAULT_SIZE,
        "quality": DEFAULT_QUALITY,
        "background": DEFAULT_BACKGROUND,
        "n": DEFAULT_N,
        "host": DEFAULT_HOST,
        "port": DEFAULT_PORT,
        "env_files": [str(p) for p in ENV_FILES],
        "tee_empire_inbox": str(TEE_EMPIRE_INBOX),
        "tee_empire_present": TEE_EMPIRE_DIR.is_dir(),
        "clemtock_dir": str(CLEMTOCK_DIR),
        "clemtock_present": CLEMTOCK_DIR.is_dir(),
        "au2_dir": str(AU2_DIR),
        "au2_present": AU2_DIR.is_dir(),
        "api_key_present": bool(api_key()),
        "openrouter_key_present": bool(openrouter_key()),
        "openrouter_models": OPENROUTER_MODELS,
        "draft_model": DRAFT_MODEL,
        "max_job_usd": MAX_JOB_USD,
        "max_video_usd": MAX_VIDEO_USD,
        "spend_guard": str(SPEND_GUARD_FILE),
    }
