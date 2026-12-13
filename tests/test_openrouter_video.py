"""No-network tests for the OpenRouter video engine (added 2026-12-08).

Catalog entries below are copied from GET /api/v1/videos/models on 2026-12-08.
Every HTTP call goes through a fake opener: nothing is sent, nothing is spent.
"""
from __future__ import annotations

import io
import json
import os
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

os.environ.setdefault("PORTRENDER_DATA", tempfile.mkdtemp(prefix="portrender-test-"))
os.environ["PORTRENDER_QUIET"] = "1"

from portrender import config, jobs, openrouter_video as orv, video  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32

CATALOG = {
    "google/veo-3.1-lite": {
        "id": "google/veo-3.1-lite", "supported_durations": [8, 4, 6],
        "supported_resolutions": ["720p", "1080p"], "supported_aspect_ratios": ["16:9", "9:16"],
        "pricing_skus": {"duration_seconds_with_audio": "0.08", "duration_seconds_without_audio": "0.05",
                         "duration_seconds_with_audio_720p": "0.05",
                         "duration_seconds_without_audio_720p": "0.03"}},
    "heygen/heygen-avatar-6-turbo": {
        "id": "heygen/heygen-avatar-6-turbo", "supported_durations": None,
        "supported_resolutions": ["1080p", "2K"], "supported_aspect_ratios": None,
        "pricing_skus": {"duration_seconds_2k": "0.0875", "duration_seconds_1080p": "0.05"}},
    "x-ai/grok-imagine-video-1.5-lite": {
        "id": "x-ai/grok-imagine-video-1.5-lite", "supported_durations": list(range(1, 16)),
        "supported_resolutions": ["480p", "720p", "1080p"], "supported_aspect_ratios": ["9:16"],
        "pricing_skus": {"cents_per_image_input": "1", "cents_per_video_output_second_480p": "2",
                         "cents_per_video_output_second_720p": "3"}},
    "bytedance/seedance-2.0-mini": {
        "id": "bytedance/seedance-2.0-mini", "supported_resolutions": ["480p", "720p"],
        "pricing_skus": {"video_tokens": "0.0000035"}},
}


def wav(seconds: float, rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(struct.pack("<h", 0) * int(seconds * rate))
    return buf.getvalue()


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class FakeOpener:
    """Scripted /videos: submit -> pending -> completed -> content."""

    def __init__(self, statuses=("in_progress", "completed"), cost=0.24):
        self.calls, self.statuses, self.cost = [], list(statuses), cost

    def open(self, req, timeout=None):
        url, method = req.full_url, req.get_method()
        self.calls.append((method, url, req.get_header("Authorization")))
        if method == "POST":
            self.body = json.loads(req.data)
            return _Resp(json.dumps({"id": "gen-vid-1", "status": "pending",
                                     "polling_url": "https://openrouter.ai/api/v1/videos/gen-vid-1"}).encode())
        if url.endswith("/content?index=0"):
            return _Resp(b"MP4BYTES")
        st = self.statuses.pop(0)
        return _Resp(json.dumps({"id": "gen-vid-1", "status": st, "error": "boom" if st == "failed" else None,
                                 "usage": {"cost": self.cost} if st == "completed" else None}).encode())


class TestPricing(unittest.TestCase):
    def rate(self, model, res, audio=False):
        return orv.per_second_usd(CATALOG[model], res, audio)

    def test_veo_lite_by_resolution_and_audio(self):
        self.assertEqual(self.rate("google/veo-3.1-lite", "720p"), 0.03)
        self.assertEqual(self.rate("google/veo-3.1-lite", "720p", audio=True), 0.05)
        self.assertEqual(self.rate("google/veo-3.1-lite", "1080p"), 0.05)   # un-suffixed = default tier

    def test_heygen_avatar_and_cents_skus(self):
        self.assertEqual(self.rate("heygen/heygen-avatar-6-turbo", "1080p"), 0.05)
        self.assertEqual(self.rate("x-ai/grok-imagine-video-1.5-lite", "720p"), 0.03)

    def test_token_billed_falls_back_high_not_cheap(self):
        est = orv.estimate("bytedance/seedance-2.0-mini", seconds=5, resolution="720p",
                           info=CATALOG["bytedance/seedance-2.0-mini"])
        self.assertEqual(est["usd_per_s"], orv.UNKNOWN_USD_PER_S)
        self.assertIn("fallback", est["priced_from"])

    def test_thirty_second_talking_head(self):
        est = orv.estimate("heygen/heygen-avatar-6-turbo", seconds=30, resolution="1080p",
                           info=CATALOG["heygen/heygen-avatar-6-turbo"])
        self.assertAlmostEqual(est["usd"], 1.50)


class TestRender(unittest.TestCase):
    body = {"model": "google/veo-3.1-lite", "prompt": "x"}

    def test_refuses_without_confirm(self):
        op = FakeOpener()
        with self.assertRaises(orv.VideoError):
            orv.render(self.body, api_key="k", est_usd=0.2, max_usd=3, confirm=False, opener=op)
        self.assertEqual(op.calls, [])

    def test_refuses_over_cap(self):
        op = FakeOpener()
        with self.assertRaises(orv.VideoError):
            orv.render(self.body, api_key="k", est_usd=5, max_usd=3, confirm=True, opener=op)
        self.assertEqual(op.calls, [])

    def test_submit_poll_download_records_cost(self):
        op = FakeOpener()
        out = orv.render(self.body, api_key="k", est_usd=0.2, max_usd=3, confirm=True,
                         opener=op, sleep=lambda s: None)
        self.assertEqual(out["mp4"], b"MP4BYTES")
        self.assertEqual(out["cost_usd"], 0.24)
        self.assertTrue(all(c[2] == "Bearer k" and c[1].startswith("https://openrouter.ai/") for c in op.calls))

    def test_failed_job_raises(self):
        op = FakeOpener(statuses=("failed",))
        with self.assertRaisesRegex(orv.VideoError, "failed: boom"):
            orv.render(self.body, api_key="k", est_usd=0.2, max_usd=3, confirm=True,
                       opener=op, sleep=lambda s: None)

    def test_key_never_sent_to_another_host(self):
        for url in ("https://evil.example/api/v1/videos/x", "http://openrouter.ai/api/v1/videos"):
            with self.assertRaises(orv.VideoError):
                orv._check_url(url)


class TestBodies(unittest.TestCase):
    def test_talking_body_carries_photo_and_voice(self):
        b = orv.build_body("heygen/heygen-avatar-6-turbo", image_refs=[PNG], audio=wav(1.0))
        kinds = [r["type"] for r in b["input_references"]]
        self.assertEqual(kinds, ["image_url", "audio_url"])
        self.assertTrue(b["input_references"][1]["audio_url"]["url"].startswith("data:audio/wav;base64,"))

    def test_clip_body_first_frame(self):
        b = orv.build_body("google/veo-3.1-lite", prompt="p", duration=4, first_frame=PNG,
                           generate_audio=False)
        self.assertEqual(b["frame_images"][0]["frame_type"], "first_frame")
        self.assertIs(b["generate_audio"], False)

    def test_wav_seconds(self):
        self.assertAlmostEqual(orv.wav_seconds(wav(2.5)), 2.5, places=2)


class TestVideoJobs(unittest.TestCase):
    def setUp(self):
        self.p_info = mock.patch.object(orv, "model_info", side_effect=lambda m, opener=None: CATALOG[m])
        self.p_info.start()
        self.p_guard = mock.patch.object(config, "spend_guard_refusal", return_value=None)
        self.p_guard.start()

    def tearDown(self):
        mock.patch.stopall()

    def _clip(self, **kw):
        return video.create_clip(prompt="hens at dawn", model="google/veo-3.1-lite", seconds=4,
                                 resolution="720p", **kw)

    def test_quote_clip(self):
        est = video.quote(self._clip())
        self.assertAlmostEqual(est["usd"], 0.12)          # 4 s x $0.03

    def test_unconfirmed_job_never_submits(self):
        man = self._clip()
        with mock.patch.object(config, "openrouter_key", return_value="k"), \
                mock.patch.object(orv, "_req") as req:
            out = video.run(man["id"])
        self.assertEqual(out["status"], "error")
        self.assertIn("not confirmed", out["error"])
        req.assert_not_called()

    def test_confirmed_clip_renders_and_records_billed_cost(self):
        man = self._clip(confirm_usd=0.12)
        fake = {"mp4": b"MP4", "cost_usd": 0.12, "job_id": "gen-vid-1"}
        with mock.patch.object(config, "openrouter_key", return_value="k"), \
                mock.patch.object(orv, "render", return_value=fake) as r:
            out = video.run(man["id"])
        self.assertEqual(out["status"], "done", out.get("error"))
        self.assertEqual(out["cost_usd"], 0.12)
        self.assertEqual(r.call_args.kwargs["max_usd"], config.MAX_VIDEO_USD)
        self.assertEqual(r.call_args.args[0]["duration"], 4)

    def test_voice_longer_than_confirmed_needs_reconfirm(self):
        with tempfile.TemporaryDirectory() as d:
            brand = Path(d) / "hen"
            brand.mkdir()
            (brand / "character.png").write_bytes(PNG)
            audio = Path(d) / "v.wav"
            audio.write_bytes(wav(40))                        # 40 s x $0.05 = $2.00
            with mock.patch.object(config, "BRANDS_DIR", Path(d)):
                man = video.create(character="hen", audio=str(audio), engine="openrouter",
                                   confirm_usd=0.50)
                with mock.patch.object(config, "openrouter_key", return_value="k"), \
                        mock.patch.object(orv, "render") as r:
                    out = video.run(man["id"])
        self.assertIn("re-confirm", out["error"])
        r.assert_not_called()

    def test_openrouter_is_an_engine_for_any_character_with_art(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "hen").mkdir()
            (Path(d) / "hen" / "character.png").write_bytes(PNG)
            with mock.patch.object(config, "BRANDS_DIR", Path(d)):
                from portrender import characters
                self.assertIn("openrouter", characters.load("hen").engines)

    def test_fields_a_model_does_not_list_are_left_out(self):
        self.assertIsNone(video._pick("9:16", None))                  # Avatar 6: no aspect list
        self.assertEqual(video._pick("9:16", ["16:9", "9:16"]), "9:16")
        self.assertEqual(video._pick("4K", ["720p", "1080p"], prefer="1080p"), "1080p")

    def test_transparent_art_is_flattened_before_upload(self):
        import shutil, subprocess
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg absent")
        rgba = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black@0.0:s=8x8,format=rgba",
                               "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
                              capture_output=True).stdout
        self.assertTrue(video._has_alpha(rgba))
        flat = video.flatten_for_video(rgba, "white")
        self.assertFalse(video._has_alpha(flat))
        self.assertEqual(video.flatten_for_video(PNG), PNG)            # no alpha: untouched

    def _failed_heygen(self, d):
        """A HeyGen job whose clemtock run failed (no HeyGen call: subprocess is faked)."""
        (Path(d) / "hen").mkdir()
        (Path(d) / "hen" / "character.png").write_bytes(PNG)
        man = video.create(character="hen", text="Fresh eggs at the stand today.",
                           engine="openrouter", confirm_usd=1.0)
        man["engine"], man["model"], man["confirm_usd"] = "heygen", "clemtock:heygen", None
        from portrender import jobs
        jobs.write(man)
        failed = mock.Mock(returncode=1, stderr=b"HeyGen 503", stdout=b"")
        with mock.patch.object(video, "clemtock_dir", return_value=Path(d)), \
                mock.patch.object(video.subprocess, "run", return_value=failed), \
                mock.patch.object(orv, "render") as r:
            out = video.run(man["id"])
        r.assert_not_called()                                   # a failure never spends by itself
        return out

    def test_heygen_failure_offers_a_priced_openrouter_retry(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(config, "BRANDS_DIR", Path(d)):
            out = self._failed_heygen(d)
        self.assertEqual(out["status"], "error")
        self.assertEqual(out["fallback"]["model"], video.FALLBACK_MODEL)
        self.assertGreater(out["fallback"]["usd"], 0)

    def test_retry_queues_a_confirmed_openrouter_job_once(self):
        from portrender import jobs
        with tempfile.TemporaryDirectory() as d, mock.patch.object(config, "BRANDS_DIR", Path(d)):
            old = self._failed_heygen(d)
            new = video.retry_on_fallback(old["id"], confirm_usd=old["fallback"]["usd"])
            self.assertEqual((new["engine"], new["status"]), ("openrouter", "queued"))
            self.assertEqual(new["retry_of"], old["id"])
            self.assertEqual(new["confirm_usd"], old["fallback"]["usd"])
            self.assertEqual(new["prompt"], old["prompt"])
            again = jobs.read(old["id"])
            self.assertEqual(again["retried_as"], new["id"])
            self.assertIsNone(video.fallback_offer(again))
            with self.assertRaises(ValueError):
                video.retry_on_fallback(old["id"], confirm_usd=1.0)

    def test_no_offer_for_other_engines_or_successes(self):
        self.assertIsNone(video.fallback_offer({"kind": "video", "engine": "openrouter", "status": "error"}))
        self.assertIsNone(video.fallback_offer({"kind": "video", "engine": "heygen", "status": "done"}))

    def test_heygen_is_still_the_default_engine(self):
        self.assertEqual(video.DEFAULT_ENGINE, os.environ.get("PORTRENDER_VIDEO_ENGINE", "heygen"))


class TestCliGate(unittest.TestCase):
    def test_clip_without_confirm_creates_no_job(self):
        from portrender import cli
        before = len(jobs.list_jobs(limit=10000))
        with mock.patch.object(orv, "model_info", side_effect=lambda m, opener=None: CATALOG[m]):
            rc = cli.main(["clip", "-p", "hens", "--model", "google/veo-3.1-lite", "--seconds", "4"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(jobs.list_jobs(limit=10000)), before)


if __name__ == "__main__":
    unittest.main()
