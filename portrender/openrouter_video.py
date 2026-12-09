"""OpenRouter video generation (``/api/v1/videos``): submit, poll, download.

Added 2026-12-08 as the switchable successor to HeyGen-direct (jimmer, 2026-12-08:
"change rule as above" — portrender may hold the OpenRouter key; the guard is a
per-key dollar limit set on OpenRouter plus the checks here, not repo location).

Shapes read from ``openrouter.ai/openapi.json`` on 2026-12-08:
  POST /videos {model, prompt, duration, resolution, aspect_ratio, generate_audio,
                frame_images[{type:image_url, image_url:{url}, frame_type}],
                input_references[{type:image_url|audio_url, ...}]}  -> 202 {id, polling_url, status}
  GET  <polling_url> -> {status: pending|in_progress|completed|failed|cancelled|expired,
                         usage:{cost}, unsigned_urls[]}
  GET  /videos/{id}/content?index=0 -> the MP4 bytes (API key; same host)
Model capabilities and per-second prices: ``GET /videos/models`` (``pricing_skus``).

Money rules, because a valid video request is billed the moment it is accepted:
  * ``estimate()`` prices a request from the live ``pricing_skus`` before submit.
    Unknown pricing (token-billed models) falls back to a deliberately high
    per-second rate, so an unknown never reads as cheap.
  * ``submit()`` refuses unless ``confirm=True`` and the estimate is under ``max_usd``.
  * Never "probe" ``POST /videos`` to discover a schema. Read ``/videos/models``.

UNVERIFIED until the first live job: that base64 ``data:`` URLs are accepted for
frame images and audio references (the spec types ``url`` as a plain string; the
cookbook only shows public https URLs). If a provider rejects them, the error says
so and the fix is a temporary public URL — not a retry loop.
"""
from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

API_BASE = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
USER_AGENT = "portrender/0.2 (+https://github.com/jimmershere/portrender)"
ALLOWED_HOSTS = {"openrouter.ai", "eu.openrouter.ai", "us.openrouter.ai"}
# Used when pricing_skus cannot price a request. High on purpose (≈ Runway Gen-4.5's
# $0.12/s ×2.5): an unknown must trip the cap rather than slip under it.
UNKNOWN_USD_PER_S = 0.30
TERMINAL_FAIL = {"failed", "cancelled", "expired"}

# Curated starting points (prices: /videos/models, 2026-12-08). Any slug works.
VIDEO_MODELS: Dict[str, str] = {
    "heygen/heygen-avatar-6-turbo": "talking head from photo + audio, $0.05/s 1080p — HeyGen successor path",
    "heygen/avatar-iv": "talking head from one photo + audio, $0.05/s",
    "heygen/heygen-avatar-6": "talking head, higher tier, $0.10/s 1080p",
    "google/veo-3.1-lite": "b-roll / image-to-video, $0.03/s 720p silent, $0.05/s with audio; 4/6/8 s",
    "x-ai/grok-imagine-video-1.5-lite": "cheapest named b-roll, $0.02/s 480p, $0.03/s 720p; 1-15 s",
    "alibaba/wan-3.0": "2-30 s clips, $0.05/s 480p, $0.10/s 720p (Wan 2.2 successor)",
}
DEFAULT_TALKING_MODEL = os.environ.get("PORTRENDER_TALKING_MODEL", "heygen/heygen-avatar-6-turbo")
DEFAULT_CLIP_MODEL = os.environ.get("PORTRENDER_CLIP_MODEL", "google/veo-3.1-lite")


class VideoError(RuntimeError):
    pass


def _check_url(url: str) -> str:
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" or u.hostname not in ALLOWED_HOSTS:
        raise VideoError(f"refusing to send the API key to {u.scheme}://{u.hostname}")
    return url


def _req(method: str, url: str, api_key: Optional[str], body: Optional[Dict[str, Any]] = None,
         timeout: float = 60.0, opener=None) -> bytes:
    headers = {"User-Agent": USER_AGENT, "X-Title": "portrender"}
    if api_key:
        _check_url(url)
        headers["Authorization"] = f"Bearer {api_key}"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with (opener or urllib.request.build_opener()).open(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            err = json.loads(raw).get("error", raw)
            raw = err.get("message", raw) if isinstance(err, dict) else str(err)
        except (ValueError, AttributeError):
            pass
        raise VideoError(f"openrouter video HTTP {e.code}: {raw[:400]}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise VideoError(f"openrouter video network error: {e}") from None


# ----------------------------------------------------------------- catalog --

_CATALOG: Dict[str, Any] = {}


def model_info(model: str, opener=None) -> Dict[str, Any]:
    """The /videos/models entry for ``model`` (cached per process; the call is free)."""
    if not _CATALOG.get("data"):
        raw = _req("GET", f"{API_BASE}/videos/models", None, opener=opener)
        _CATALOG["data"] = {m["id"]: m for m in json.loads(raw).get("data", [])}
    info = _CATALOG["data"].get(model)
    if not info:
        raise VideoError(f"{model!r} is not an OpenRouter video model (see GET /videos/models)")
    return info


def per_second_usd(info: Dict[str, Any], resolution: str, audio: bool) -> Optional[float]:
    """Price one output second from ``pricing_skus``; None if the model is token-billed."""
    skus = {k: float(v) for k, v in (info.get("pricing_skus") or {}).items()
            if _is_number(v)}
    res = (resolution or "").lower()
    def usd(key: str) -> Optional[float]:
        if key not in skus:
            return None
        return skus[key] / 100 if key.startswith("cents_") else skus[key]
    aud = "with_audio" if audio else "without_audio"
    # Most specific first; un-suffixed keys are the model's default tier (1080p on Veo).
    for key in (f"duration_seconds_{aud}_{res}", f"duration_seconds_{res}",
                f"cents_per_video_output_second_{res}", f"cents_per_second_output_{res}",
                f"duration_seconds_{aud}", "cents_per_second_output", "duration_seconds"):
        if usd(key) is not None:
            return usd(key)
    return None


def _is_number(v: Any) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def estimate(model: str, *, seconds: float, resolution: str = "", audio: bool = False,
             info: Optional[Dict[str, Any]] = None, opener=None) -> Dict[str, Any]:
    info = info or model_info(model, opener=opener)
    rate = per_second_usd(info, resolution, audio)
    known = rate is not None
    rate = rate if known else UNKNOWN_USD_PER_S
    return {"usd": round(rate * max(seconds, 1.0), 4), "usd_per_s": rate, "seconds": seconds,
            "priced_from": "pricing_skus" if known else f"fallback ${UNKNOWN_USD_PER_S}/s (token-billed)"}


# ------------------------------------------------------------------- media --

def data_url(blob: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(blob).decode()}"


def image_mime(blob: bytes) -> str:
    if blob[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if blob[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if blob[:4] == b"RIFF" and blob[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"


def audio_mime(blob: bytes) -> str:
    if blob[:4] == b"RIFF" and blob[8:12] == b"WAVE":
        return "audio/wav"
    return "audio/mpeg"


def wav_seconds(blob: bytes) -> Optional[float]:
    """Duration of a PCM WAV from its header (stdlib only)."""
    import io
    import wave
    try:
        with wave.open(io.BytesIO(blob)) as w:
            return w.getnframes() / float(w.getframerate())
    except (wave.Error, EOFError, ZeroDivisionError):
        return None


# -------------------------------------------------------------------- jobs --

def build_body(model: str, *, prompt: str = "", duration: Optional[int] = None,
               resolution: str = "", aspect_ratio: str = "", generate_audio: Optional[bool] = None,
               first_frame: Optional[bytes] = None, last_frame: Optional[bytes] = None,
               image_refs: Optional[List[bytes]] = None, audio: Optional[bytes] = None) -> Dict[str, Any]:
    body: Dict[str, Any] = {"model": model}
    if prompt:
        body["prompt"] = prompt
    if duration:
        body["duration"] = int(duration)
    if resolution:
        body["resolution"] = resolution
    if aspect_ratio:
        body["aspect_ratio"] = aspect_ratio
    if generate_audio is not None:
        body["generate_audio"] = bool(generate_audio)
    frames = []
    for blob, kind in ((first_frame, "first_frame"), (last_frame, "last_frame")):
        if blob:
            frames.append({"type": "image_url", "image_url": {"url": data_url(blob, image_mime(blob))},
                           "frame_type": kind})
    if frames:
        body["frame_images"] = frames
    refs = [{"type": "image_url", "image_url": {"url": data_url(b, image_mime(b))}}
            for b in (image_refs or [])]
    if audio:
        refs.append({"type": "audio_url", "audio_url": {"url": data_url(audio, audio_mime(audio))}})
    if refs:
        body["input_references"] = refs
    return body


def render(body: Dict[str, Any], *, api_key: str, est_usd: float, max_usd: float, confirm: bool,
           poll_s: float = 15.0, timeout_s: float = 1800.0, log=None, opener=None,
           sleep=time.sleep) -> Dict[str, Any]:
    """Submit, poll to completion, download. Returns {mp4, cost_usd, job_id}."""
    if not confirm:
        raise VideoError(f"not confirmed: this clip is estimated at ${est_usd:.2f}. "
                         "Re-run with --confirm (CLI) or confirm in the UI.")
    if est_usd > max_usd:
        raise VideoError(f"estimated ${est_usd:.2f} exceeds the per-clip cap ${max_usd:.2f} "
                         "(PORTRENDER_MAX_VIDEO_USD)")
    say = log or (lambda m: None)
    job = json.loads(_req("POST", f"{API_BASE}/videos", api_key, body, opener=opener))
    jid = job.get("id") or ""
    poll_url = _check_url(job.get("polling_url") or f"{API_BASE}/videos/{jid}")
    say(f"[openrouter] video job {jid} submitted ({body['model']}, est ${est_usd:.2f})")
    t0 = time.time()
    while job.get("status") != "completed":
        if job.get("status") in TERMINAL_FAIL:
            raise VideoError(f"video job {jid} {job['status']}: {job.get('error') or 'no detail'}")
        if time.time() - t0 > timeout_s:
            raise VideoError(f"video job {jid} still {job.get('status')} after {timeout_s:.0f}s "
                             "(it may still bill; check OpenRouter activity)")
        sleep(poll_s)
        job = json.loads(_req("GET", poll_url, api_key, opener=opener))
        say(f"[openrouter] {jid}: {job.get('status')} {job.get('status_detail') or ''} "
            f"{'%.0f%%' % job['progress'] if job.get('progress') is not None else ''}".rstrip())
    host = urllib.parse.urlparse(poll_url)
    content = f"{host.scheme}://{host.hostname}/api/v1/videos/{jid}/content?index=0"
    mp4 = _req("GET", content, api_key, timeout=600, opener=opener)
    cost = (job.get("usage") or {}).get("cost")
    return {"mp4": mp4, "cost_usd": float(cost) if cost is not None else None, "job_id": jid}
