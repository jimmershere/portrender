"""Thin urllib client for OpenRouter's image generation API (``POST /api/v1/images``).

Why a second backend: one OpenRouter key reaches ~70 image models (OpenAI's own
gpt-image family, Google Nano Banana, FLUX, Seedream, Qwen Image, Recraft vector
…) and the response carries the **real** USD cost in ``usage.cost`` — so the
job manifest records what was charged instead of a PRICE_TABLE guess.

Shapes read from https://openrouter.ai/openapi.json on 2026-12-08 (not from
memory): request ``{model, prompt, n, size | resolution + aspect_ratio,
quality, background, output_format, input_references[], seed}``; response
``{created, data:[{b64_json | url, media_type}], usage:{cost, ...}}``.

Scope is the same as ``openai_images``: an Images API call, no LLM, no agent
loop (CLAUDE.md, "Granted exception to fleet rule 1"). Video is in
``openrouter_video.py`` (rule changed 2026-12-08).

Robustness choices:
  * One image per request, looped ``n`` times. Several providers reject
    ``n > 1``; looping costs the same and lets the per-job cap stop early.
  * ``openai/*`` models get the explicit pixel ``size``; everything else gets a
    ``resolution`` tier + ``aspect_ratio`` derived from it, because xAI and
    Sourceful reject explicit pixel sizes (per the spec's ``size`` notes).
  * Per-job spend cap (``max_usd``): stops before the next request once the
    running real cost reaches it. Images already paid for are still returned.
"""
from __future__ import annotations

import base64
import json
import math
import os
import random
import re
import time
import urllib.error
import urllib.request
from typing import Dict, List, Optional, Sequence

from .openai_images import ImageResult, ImagesError, _mime_for

API_BASE = os.environ.get("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
USER_AGENT = "portrender/0.2 (+https://github.com/jimmershere/portrender)"

# Normalised enums from the OpenAPI spec (2026-12-08).
ASPECTS = ["1:1", "1:2", "1:3", "1:4", "2:1", "2:3", "3:1", "3:2", "3:4", "4:1", "4:3",
           "4:5", "5:4", "5:7", "7:5", "9:16", "16:9", "21:9", "9:21"]
RES_TIERS = [(512, "512"), (768, "768"), (1024, "1K"), (1536, "1.5K"), (2048, "2K"),
             (2560, "2.5K"), (3584, "3.5K"), (4096, "4K")]


def is_openrouter_model(model: str) -> bool:
    """OpenRouter slugs are ``author/model``; OpenAI-direct names have no slash."""
    return "/" in (model or "")


def size_params(model: str, size: str) -> Dict[str, str]:
    """Map portrender's ``WxH`` size onto what the target provider accepts."""
    if not size or size == "auto":
        return {}
    if model.startswith("openai/"):
        return {"size": size}
    try:
        w, h = (int(x) for x in size.lower().split("x", 1))
    except ValueError:
        return {"size": size}            # a tier such as "2K" passes straight through
    g = math.gcd(w, h)
    ratio = f"{w // g}:{h // g}"
    if ratio not in ASPECTS:
        target = w / h
        ratio = min(ASPECTS, key=lambda a: abs(int(a.split(':')[0]) / int(a.split(':')[1]) - target))
    long_side = max(w, h)
    tier = next((t for px, t in RES_TIERS if long_side <= px), "4K")
    return {"resolution": tier, "aspect_ratio": ratio}


_UNSUPPORTED = re.compile(r"does not support:\s*([a-z_][a-z_, ]*)", re.I)
# Fields a model may refuse that the request can safely do without. Never the
# prompt, model, n or references: dropping those would change what is drawn.
DROPPABLE = ("background", "quality", "output_format", "seed", "resolution", "aspect_ratio", "size")


def unsupported_fields(message: str) -> List[str]:
    """Parse OpenRouter's free 400, e.g. 'FLUX 3 Image does not support: background.'
    (seen live 2026-12-09), into the droppable field names it lists."""
    m = _UNSUPPORTED.search(message or "")
    if not m:
        return []
    names = [x.strip().lower() for x in m.group(1).split(",")]
    return [x for x in names if x in DROPPABLE]


def _headers(api_key: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
            "User-Agent": USER_AGENT, "X-Title": "portrender"}


def _post(url: str, body: Dict[str, object], api_key: str, timeout: float, max_retries: int,
          log=None, opener=None) -> Dict[str, object]:
    open_ = (opener or urllib.request.build_opener()).open
    data = json.dumps(body).encode("utf-8")
    attempt = 0
    while True:
        attempt += 1
        req = urllib.request.Request(url, data=data, headers=_headers(api_key), method="POST")
        try:
            with open_(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            msg = raw
            try:
                err = json.loads(raw).get("error", {})
                msg = err.get("message", raw) if isinstance(err, dict) else str(err)
            except Exception:  # noqa: BLE001
                pass
            # 402 = out of credits: never retry, it will not heal by itself.
            retryable = e.code in (429, 524, 529) or 500 <= e.code < 600
            if not retryable or attempt > max_retries:
                raise ImagesError(f"openrouter HTTP {e.code}: {msg[:300]}", e.code, raw) from None
            err_text = f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if attempt > max_retries:
                raise ImagesError(f"openrouter network error: {e}") from None
            err_text = f"network error: {e}"
        sleep = min(30.0, (2 ** attempt) + random.random())
        if log:
            log(f"[openrouter] attempt {attempt} failed ({err_text}); retrying in {sleep:.0f}s")
        time.sleep(sleep)


def _fetch(url: str, timeout: float, opener=None) -> bytes:
    """Download a signed output URL. No API key is sent: signed links are bearer links."""
    if not url.startswith("https://"):
        raise ImagesError(f"refusing non-https image url: {url[:80]}")
    with (opener or urllib.request.build_opener()).open(url, timeout=timeout) as r:
        return r.read()


def _data_url(blob: bytes) -> str:
    return f"data:{_mime_for(blob)};base64,{base64.b64encode(blob).decode()}"


def generate(prompt: str, *, api_key: str, model: str, n: int = 1, size: str = "1024x1024",
             quality: str = "high", background: str = "auto", output_format: str = "png",
             references: Optional[Sequence[bytes]] = None, seed: Optional[int] = None,
             max_usd: Optional[float] = None, timeout: float = 300.0, max_retries: int = 3,
             log=None, opener=None) -> ImageResult:
    """Generate ``n`` images (or edit, when ``references`` are given)."""
    body: Dict[str, object] = {"model": model, "prompt": prompt, "n": 1,
                               "output_format": output_format}
    body.update(size_params(model, size))
    if quality and quality != "auto":
        body["quality"] = quality
    if background and background != "auto":
        body["background"] = background
    if seed is not None:
        body["seed"] = int(seed)
    if references:
        body["input_references"] = [{"type": "image_url", "image_url": {"url": _data_url(b)}}
                                    for b in list(references)[:16]]
    images: List[bytes] = []
    revised: List[Optional[str]] = []
    cost, calls, media = 0.0, 0, []
    stopped = None
    for i in range(max(1, int(n))):
        if max_usd is not None and i > 0 and cost >= max_usd:
            stopped = f"per-job cap ${max_usd:.2f} reached after {i} image(s) (${cost:.4f})"
            if log:
                log(f"[openrouter] {stopped}; not requesting more")
            break
        try:
            resp = _post(f"{API_BASE}/images", body, api_key, timeout, max_retries, log, opener)
        except ImagesError as exc:
            drop = [f for f in unsupported_fields(str(exc)) if f in body]
            if i > 0 or not drop:
                raise
            for f in drop:
                body.pop(f)
            if log:
                log(f"[openrouter] {model} does not support {', '.join(drop)}: dropped, retrying once "
                    "(the refusal is free)" + ("; output will NOT be transparent" if "background" in drop else ""))
            resp = _post(f"{API_BASE}/images", body, api_key, timeout, max_retries, log, opener)
        calls += 1
        usage = resp.get("usage") or {}
        cost += float(usage.get("cost") or 0)
        items = resp.get("data") or []
        if not items:
            raise ImagesError("openrouter returned no image (provider may have refused the prompt)")
        for it in items:
            if it.get("b64_json"):
                images.append(base64.b64decode(it["b64_json"]))
            elif it.get("url"):
                images.append(_fetch(it["url"], timeout, opener))
            else:
                raise ImagesError("openrouter image item had neither b64_json nor url")
            revised.append(None)
            media.append(it.get("media_type"))
    usage_out = {"provider": "openrouter", "cost_usd": round(cost, 6), "requests": calls,
                 "media_types": media}
    if stopped:
        usage_out["stopped"] = stopped
    return ImageResult(images=images, revised_prompts=revised, usage=usage_out,
                       raw_meta={"model": model})


def probe(api_key: str, timeout: float = 15.0, opener=None) -> Dict[str, object]:
    """Auth-only check via ``GET /key``: reports the key's usage and limit, spends nothing."""
    req = urllib.request.Request(f"{API_BASE}/key", headers=_headers(api_key))
    try:
        with (opener or urllib.request.build_opener()).open(req, timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8")).get("data") or {}
        return {"ok": True, "usage_daily": d.get("usage_daily"), "usage_monthly": d.get("usage_monthly"),
                "limit": d.get("limit"), "limit_remaining": d.get("limit_remaining")}
    except urllib.error.HTTPError as e:
        return {"ok": False, "status": e.code}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": type(e).__name__}
