"""Video jobs — a talking-character clip, reviewed in the same queue as artwork.

portrender already owns a review loop: render, look, approve/reject/star, hand off. A
draft video is the same shape of problem, so a video is a **job kind** rather than a
parallel system. The existing gallery, lightbox, approve keys and export routing all work
on it unchanged.

## Engines

* ``openrouter`` (added 2026-12-08, switchable; the planned HeyGen successor) -- portrender
  calls OpenRouter's ``/videos`` itself (``openrouter_video.py``). Talking characters go to
  a HeyGen avatar model *through OpenRouter* with the character photo + a voice track; the
  voice is a free local Chatterbox render via clemtock when no ``--audio`` is given.
  ``clip`` jobs (b-roll, image-to-video) use the same engine.
* ``heygen`` -- still the default until the bake-off. Shells out to clemtock, which holds the
  HeyGen key: ``python3 -m clemtock avatar --provider heygen --brand <character> ...``.
* ``cartoon`` -- free local sprite lip-sync, also in clemtock.

**Rule changed 2026-12-08 (jimmer).** "clemtock holds every video key" is replaced by: the
OpenRouter key may live here, and what protects money is (1) a dollar limit set on that key
at OpenRouter, (2) Tinker's spend guard, (3) a per-clip cap and an explicit confirm here.
Reason: portrender already holds an OpenRouter key for images, and that key can call
``/videos`` whichever repo the code sits in. Social/publishing credentials are unchanged:
never here. The UI is still unauthenticated, so keep it on loopback or ``--iface``.

Delegation is still the answer to publishing: portrender records the *decision* and
triggers the tool that owns the *credential*. It never posts anything itself — see
CLAUDE.md, "Nothing here publishes".
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import characters, config, jobs, openrouter_video as orv

ENGINES = ("heygen", "cartoon", "openrouter")
DEFAULT_ENGINE = os.environ.get("PORTRENDER_VIDEO_ENGINE", "heygen")


def clemtock_dir() -> Path:
    d = config.CLEMTOCK_DIR
    if not (d / "backend" / "clemtock").is_dir():
        raise RuntimeError(
            f"clemtock not found at {d} — set CLEMTOCK_DIR. portrender delegates video "
            f"rendering to it rather than holding provider keys itself.")
    return d


def create(*, character: str, text: str = "", engine: str = "", label: str = "",
           aspect: str = "9:16", notes: str = "", audio: str = "", model: str = "",
           resolution: str = "", confirm_usd: Optional[float] = None,
           framing: str = "") -> Dict[str, Any]:
    """Queue a video job. Nothing is rendered and nothing is spent until run()."""
    engine = (engine or DEFAULT_ENGINE).lower()
    if engine not in ENGINES:
        raise ValueError(f"engine must be one of {', '.join(ENGINES)}")
    char = characters.load(character)
    if not char.has_art:
        raise ValueError(f"character {character!r} has no artwork ({char.dir}/character.png)")
    if engine == "heygen" and not char.can_heygen:
        raise ValueError(f"{character!r} cannot use heygen: " + "; ".join(char.blockers()))
    if engine == "cartoon" and not char.can_local:
        raise ValueError(f"{character!r} cannot use the local engine: "
                         + "; ".join(char.blockers()))

    if not text and not audio:
        raise ValueError("give text to speak, or audio to lip-sync")
    or_model = (model or orv.DEFAULT_TALKING_MODEL) if engine == "openrouter" else ""
    man = jobs.create(
        kind="video", prompt=text or f"[audio] {Path(audio).name}",
        label=label or (text[:48] if text else Path(audio).stem), brand=character,
        template=None, vars={}, model=or_model or f"clemtock:{engine}", n=1,
        size=aspect, quality="-", background="-", output_format="mp4", notes=notes)
    man["character"] = character
    man["engine"] = engine
    man["audio"] = str(Path(audio).resolve()) if audio else ""
    man["aspect"] = aspect
    man["mode"] = "talking"
    man["framing"] = framing or TALKING_FRAMING
    man["resolution"] = resolution
    man["confirm_usd"] = confirm_usd
    jobs.write(man)
    return man


def create_clip(*, prompt: str, model: str = "", seconds: int = 5, resolution: str = "720p",
                aspect: str = "9:16", first_frame: str = "", last_frame: str = "",
                audio: bool = False, label: str = "", brand: Optional[str] = None,
                notes: str = "", confirm_usd: Optional[float] = None) -> Dict[str, Any]:
    """Queue an OpenRouter clip: text-to-video, or image-to-video from an approved still."""
    if not prompt and not first_frame:
        raise ValueError("give a prompt, a first frame, or both")
    for f in (first_frame, last_frame):
        if f and not Path(f).is_file():
            raise ValueError(f"frame image not found: {f}")
    man = jobs.create(
        kind="video", prompt=prompt, label=label or (prompt[:48] or Path(first_frame).stem),
        brand=brand, template=None, vars={}, model=model or orv.DEFAULT_CLIP_MODEL, n=1,
        size=aspect, quality="-", background="-", output_format="mp4", notes=notes)
    man.update(engine="openrouter", mode="clip", seconds=int(seconds), resolution=resolution,
               aspect=aspect, generate_audio=bool(audio), confirm_usd=confirm_usd,
               first_frame=str(Path(first_frame).resolve()) if first_frame else "",
               last_frame=str(Path(last_frame).resolve()) if last_frame else "", audio="")
    jobs.write(man)
    return man


def estimate_text_seconds(text: str) -> float:
    """Speech length guess before the voice exists: ~2.5 words/s, +20% margin."""
    return max(3.0, len((text or "").split()) / 2.5 * 1.2)


def quote(man: Dict[str, Any], *, seconds: Optional[float] = None) -> Dict[str, Any]:
    """Dollar estimate for an openrouter video job (free: reads /videos/models)."""
    info = orv.model_info(man["model"])
    res = _pick(man.get("resolution"), info.get("supported_resolutions"), prefer="1080p")
    if seconds is None:
        seconds = man.get("seconds") or (
            orv.wav_seconds(Path(man["audio"]).read_bytes()) if man.get("audio") else None) \
            or estimate_text_seconds(man.get("prompt", ""))
    est = orv.estimate(man["model"], seconds=float(seconds), resolution=res or "",
                       audio=bool(man.get("generate_audio")), info=info)
    est.update(model=man["model"], resolution=res, cap_usd=config.MAX_VIDEO_USD)
    return est


def _pick(want: Optional[str], supported: Optional[List[Any]], prefer: str = "") -> Optional[str]:
    """A value the model lists, or None to leave the field out.

    No list means the model does not take the field (HeyGen Avatar 6 rejects
    aspect_ratio with a 400: "the output follows the reference media")."""
    if not supported:
        return None
    sup = [str(x) for x in supported]
    if want and want in sup:
        return want
    if prefer in sup:
        return prefer
    return sup[0]


TALKING_BG = os.environ.get("PORTRENDER_TALKING_BG", "white")
# "portrait" = clemtock's head-and-shoulders crop (make_portrait), the same image the
# HeyGen-direct path animates; "full" = the whole character art. Bake-off 2026-12-08:
# full-body framing made the face ~1/8 of the frame and the lip-sync hard to read.
TALKING_FRAMING = os.environ.get("PORTRENDER_TALKING_FRAMING", "portrait")
TALKING_DIRECTION = os.environ.get(
    "PORTRENDER_TALKING_DIRECTION",
    "Keep the exact pose, hands, outfit and framing of the reference image. "
    "Animate only the face, lip-sync and small natural head movement.")


def _has_alpha(blob: bytes) -> bool:
    """PNG colour type 4 or 6 (grey+alpha, RGBA), read from IHDR."""
    return blob[:8] == b"\x89PNG\r\n\x1a\n" and len(blob) > 25 and blob[25] in (4, 6)


def flatten_for_video(blob: bytes, color: str = "") -> bytes:
    """Composite a transparent PNG onto a solid colour before it goes to a video model.

    Measured 2026-12-08: video models drop alpha and render whatever RGB hides under
    it. jimmer's character.png hides a painted grey/white checkerboard there (it showed
    up in the Avatar 6 output). Flattening makes the background
    a choice (PORTRENDER_TALKING_BG) instead of an accident."""
    if not _has_alpha(blob) or not shutil.which("ffmpeg"):
        return blob
    color = color or TALKING_BG
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c={color}", "-f", "png_pipe", "-i", "-",
         "-filter_complex", "[0][1]scale2ref[bg][fg];[bg][fg]overlay=format=auto,format=rgb24",
         "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
        input=blob, capture_output=True, timeout=120)
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError("could not flatten character art: "
                           + proc.stderr.decode("utf-8", "replace")[-200:])
    return proc.stdout


def _portrait(slug: str, out: Path) -> Path:
    """clemtock's square head-and-shoulders crop, so both engines animate the same face."""
    code = ("import sys; from pathlib import Path; "
            "from clemtock.providers.heygen_character import make_portrait; "
            "make_portrait(sys.argv[1], Path(sys.argv[2]))")
    proc = subprocess.run(["python3", "-c", code, slug, str(out)],
                          cwd=str(clemtock_dir() / "backend"), capture_output=True, timeout=120)
    if proc.returncode != 0 or not out.is_file():
        raise RuntimeError("portrait crop failed: "
                           + proc.stderr.decode("utf-8", "replace").strip()[-200:])
    return out


def _synthesize_voice(man: Dict[str, Any], out: Path) -> Path:
    """Free local voice via clemtock's Chatterbox (the venv worker it already manages)."""
    char = characters.load(man["character"])
    ref = char.voice_ref
    code = ("import sys; from pathlib import Path; "
            "from clemtock.providers.chatterbox_voice import ChatterboxVoice as V; "
            "V().synthesize(sys.argv[1], Path(sys.argv[2]), "
            "voice_ref=Path(sys.argv[3]) if sys.argv[3] else None)")
    proc = subprocess.run(["python3", "-c", code, man["prompt"], str(out), str(ref or "")],
                          cwd=str(clemtock_dir() / "backend"), capture_output=True, timeout=1800)
    if proc.returncode != 0 or not out.is_file():
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-4:]
        raise RuntimeError("Chatterbox voice failed: " + (" / ".join(tail) or "no output"))
    return out


def _run_openrouter(man: Dict[str, Any], d: Path, out: Path) -> None:
    jid = man["id"]
    key = config.openrouter_key()
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY not set (env or one of PORTRENDER_ENV_FILES)")
    refusal = config.spend_guard_refusal()
    if refusal:
        raise RuntimeError(refusal)
    info = orv.model_info(man["model"])
    aspect = _pick(man.get("aspect"), info.get("supported_aspect_ratios"))
    res = _pick(man.get("resolution"), info.get("supported_resolutions"), prefer="1080p")
    if man.get("mode") == "clip":
        durs = [str(x) for x in info.get("supported_durations") or [] if int(x) > 0]
        seconds = int(_pick(str(man.get("seconds") or 5), durs) or 5)
        make_body = lambda: orv.build_body(  # noqa: E731 -- built after the money checks
            man["model"], prompt=man.get("prompt", ""), duration=seconds, resolution=res or "",
            aspect_ratio=aspect or "", generate_audio=bool(man.get("generate_audio")),
            first_frame=Path(man["first_frame"]).read_bytes() if man.get("first_frame") else None,
            last_frame=Path(man["last_frame"]).read_bytes() if man.get("last_frame") else None)
    else:
        char = characters.load(man["character"])
        voice = Path(man["audio"]) if man.get("audio") else None
        if voice is None:
            jobs.log(jid, "voice: Chatterbox (local, free)")
            voice = _synthesize_voice(man, d / "voice.wav")
            man["audio"] = str(voice)
        blob = voice.read_bytes()
        seconds = orv.wav_seconds(blob) or _duration(voice) or estimate_text_seconds(man["prompt"])
        framing = man.get("framing") or TALKING_FRAMING

        def make_body() -> Dict[str, Any]:
            art = (_portrait(man["character"], d / "portrait.png").read_bytes()
                   if framing == "portrait" else flatten_for_video(char.image.read_bytes()))
            jobs.log(jid, f"framing: {framing}")
            return orv.build_body(man["model"], prompt=TALKING_DIRECTION, resolution=res or "",
                                  aspect_ratio=aspect or "", image_refs=[art], audio=blob)
    est = orv.estimate(man["model"], seconds=float(seconds), resolution=res or "",
                       audio=bool(man.get("generate_audio")), info=info)
    man["estimate"] = est
    confirmed = man.get("confirm_usd")
    # The confirm was given against an estimate; a real voice track that runs much longer
    # than the text guess needs a fresh confirm, not a silent overrun.
    if confirmed is not None and est["usd"] > max(confirmed * 1.25, confirmed + 0.25):
        raise RuntimeError(f"real estimate ${est['usd']:.2f} is above the confirmed "
                           f"${confirmed:.2f}; re-confirm to render")
    jobs.log(jid, f"openrouter {man['model']} {seconds:.1f}s {res} {aspect} est ${est['usd']:.2f} "
                  f"({est['priced_from']})")
    got = orv.render(make_body(), api_key=key, est_usd=est["usd"], max_usd=config.MAX_VIDEO_USD,
                     confirm=confirmed is not None, log=lambda m: jobs.log(jid, m))
    out.write_bytes(got["mp4"])
    man["openrouter_job"] = got["job_id"]
    man["cost_usd"] = got["cost_usd"]
    man["cost_estimate"] = got["cost_usd"] if got["cost_usd"] is not None else est["usd"]


def run(jid: str, *, dry_run: bool = False) -> Dict[str, Any]:
    """Render a queued video job by driving clemtock."""
    man = jobs.read(jid)
    if man.get("status") == "done":
        return man
    man["status"] = "running"
    man["started"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    jobs.write(man)
    d = jobs.job_dir(jid)
    out = d / "01.mp4"
    engine = man.get("engine", DEFAULT_ENGINE)
    t0 = time.time()

    try:
        if dry_run:
            jobs.log(jid, "dry-run: no clemtock or OpenRouter call, no spend")
            out.write_bytes(b"")
        elif engine == "openrouter":
            _run_openrouter(man, d, out)
        else:
            root = clemtock_dir()
            cmd = ["python3", "-m", "clemtock", "avatar",
                   "--provider", engine, "--brand", man["character"], "--out", str(out)]
            if man.get("audio"):
                cmd += ["--audio", man["audio"]]
            else:
                cmd += ["--text", man["prompt"]]
            jobs.log(jid, "clemtock: " + " ".join(cmd[3:]))
            proc = subprocess.run(cmd, cwd=str(root / "backend"),
                                  capture_output=True, timeout=3600)
            tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-6:]
            for line in tail:
                jobs.log(jid, "  " + line)
            if proc.returncode != 0 or not out.is_file():
                raise RuntimeError("clemtock failed: " + (" / ".join(tail) or "no output"))

        # A poster frame, so the gallery can show the draft without playing it.
        thumb = d / "01.thumb.jpg"
        if out.stat().st_size and shutil.which("ffmpeg"):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(out),
                            "-frames:v", "1", "-vf", "scale=384:-1", str(thumb)],
                           capture_output=True, timeout=120)

        duration = _duration(out)
        man["images"] = [{
            "n": 1, "file": out.name, "thumb": thumb.name if thumb.is_file() else None,
            "status": "pending", "note": None, "starred": False,
            "video": True, "duration": duration,
        }]
        man["status"] = "done"
        man["elapsed"] = round(time.time() - t0, 1)
        man["duration"] = duration
        man["error"] = None
    except Exception as exc:  # noqa: BLE001
        man["status"] = "error"
        man["error"] = str(exc)[:500]
        jobs.log(jid, f"ERROR: {man['error']}")
        if engine == "heygen" and not dry_run:
            try:
                man["fallback"] = fallback_offer(man)
                if man["fallback"]:
                    jobs.log(jid, f"OpenRouter retry on offer: {man['fallback']['model']} "
                                  f"~${man['fallback']['usd']:.2f} (one click, not automatic)")
            except Exception as e2:  # noqa: BLE001 -- pricing is best effort
                jobs.log(jid, f"no OpenRouter retry offered: {e2}")
    jobs.write(man)
    return man


# ------------------------------------------------------------ fallback --
# jimmer, 2026-12-10: HeyGen direct is the top-quality engine; OpenRouter (Avatar 6
# Turbo) is the alternative when it fails. A ONE-CLICK retry, never automatic: a
# HeyGen outage must not spend OpenRouter money without a human looking at the price.

FALLBACK_MODEL = os.environ.get("PORTRENDER_FALLBACK_MODEL", orv.DEFAULT_TALKING_MODEL)


def fallback_offer(man: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """What a retry on OpenRouter would cost, for a failed HeyGen job. None = no offer."""
    if man.get("kind") != "video" or man.get("engine") != "heygen" \
            or man.get("status") != "error" or man.get("retried_as"):
        return None
    if not characters.load(man["character"]).can_openrouter:
        return None
    est = quote(dict(man, model=FALLBACK_MODEL, resolution=""))
    return {"engine": "openrouter", "model": FALLBACK_MODEL, "usd": est["usd"],
            "seconds": est.get("seconds"), "resolution": est.get("resolution"),
            "priced_from": est.get("priced_from"), "cap_usd": est["cap_usd"]}


def retry_on_fallback(jid: str, *, confirm_usd: float) -> Dict[str, Any]:
    """Queue the failed HeyGen job again on OpenRouter, at a price the operator saw.

    Same character, same words or the same voice track. Spend is still checked in
    _run_openrouter against ``confirm_usd``, the cap and the spend guard."""
    old = jobs.read(jid)
    offer = fallback_offer(old)
    if not offer:
        raise ValueError(f"{jid}: no OpenRouter retry on offer (only a failed HeyGen job, once)")
    if offer["usd"] > offer["cap_usd"]:
        raise ValueError(f"estimated ${offer['usd']:.2f} is over the per-clip cap ${offer['cap_usd']:.2f}")
    audio = old.get("audio") or ""
    new = create(character=old["character"], text="" if audio else old.get("prompt", ""),
                 audio=audio, engine="openrouter", model=offer["model"],
                 label=f"{old.get('label') or old['character']} · OpenRouter retry",
                 aspect=old.get("aspect") or "9:16", notes=old.get("notes") or "",
                 confirm_usd=float(confirm_usd))
    new["retry_of"] = jid
    jobs.write(new)
    old["retried_as"] = new["id"]
    old["fallback"] = None
    jobs.write(old)
    jobs.log(jid, f"retry on OpenRouter queued as {new['id']} (confirmed ${float(confirm_usd):.2f})")
    return new


def _duration(path: Path) -> Optional[float]:
    if not shutil.which("ffprobe") or not path.is_file() or not path.stat().st_size:
        return None
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "csv=p=0", str(path)],
                             capture_output=True, timeout=60).stdout.decode().strip()
        return round(float(out), 2)
    except (ValueError, subprocess.SubprocessError):
        return None


def pending_review() -> List[Dict[str, Any]]:
    """Video jobs with at least one image still awaiting a verdict."""
    out = []
    for man in (jobs.read(j["id"]) for j in jobs.list_jobs(limit=500)):
        if man.get("kind") != "video":
            continue
        if any(i.get("status") == "pending" for i in man.get("images") or []):
            out.append(jobs.summarize(man))
    return out
