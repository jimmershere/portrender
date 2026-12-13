"""No-network tests for the OpenRouter image backend (added 2026-12-08).

Every request goes through a fake opener, so nothing is sent and nothing is spent.
"""
from __future__ import annotations

import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("PORTRENDER_DATA", tempfile.mkdtemp(prefix="portrender-test-"))
os.environ["PORTRENDER_QUIET"] = "1"

from portrender import config, jobs, openrouter_images as orim  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16 + (64).to_bytes(4, "big") + (64).to_bytes(4, "big")


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class FakeOpener:
    def __init__(self, cost=0.0075, items=1):
        self.bodies, self.cost, self.items = [], cost, items

    def open(self, req, timeout=None):
        self.bodies.append(json.loads(req.data.decode()))
        self.headers = dict(req.header_items())
        return _Resp(json.dumps({
            "created": 1, "usage": {"cost": self.cost},
            "data": [{"b64_json": base64.b64encode(PNG).decode(), "media_type": "image/png"}] * self.items,
        }).encode())


class TestSizeMapping(unittest.TestCase):
    def test_openai_models_keep_explicit_pixels(self):
        self.assertEqual(orim.size_params("openai/gpt-image-2.6-flare", "1536x1024"), {"size": "1536x1024"})

    def test_other_models_get_tier_and_ratio(self):
        self.assertEqual(orim.size_params("qwen/qwen-image-3-pro", "1024x1024"),
                         {"resolution": "1K", "aspect_ratio": "1:1"})
        self.assertEqual(orim.size_params("x", "1536x1024"), {"resolution": "1.5K", "aspect_ratio": "3:2"})
        self.assertEqual(orim.size_params("x", "1024x1536"), {"resolution": "1.5K", "aspect_ratio": "2:3"})

    def test_auto_and_odd_ratios(self):
        self.assertEqual(orim.size_params("x", "auto"), {})
        self.assertEqual(orim.size_params("x", "1000x1010")["aspect_ratio"], "1:1")   # nearest supported

    def test_routing_is_by_slash(self):
        self.assertTrue(orim.is_openrouter_model("google/gemini-nano-banana-3"))
        self.assertFalse(orim.is_openrouter_model("gpt-image-2.5-flare"))


class TestGenerate(unittest.TestCase):
    def test_loops_one_image_per_request_and_sums_real_cost(self):
        op = FakeOpener(cost=0.0075)
        res = orim.generate("a lighthouse", api_key="k", model="black-forest-labs/flux-3-1-image",
                            n=3, quality="low", opener=op)
        self.assertEqual(len(res.images), 3)
        self.assertEqual(len(op.bodies), 3)
        self.assertTrue(all(b["n"] == 1 for b in op.bodies))
        self.assertEqual(op.bodies[0]["quality"], "low")
        self.assertAlmostEqual(res.usage["cost_usd"], 0.0225)
        self.assertEqual(op.headers.get("Authorization"), "Bearer k")

    def test_unsupported_field_is_dropped_once_and_logged(self):
        """Live 2026-12-09: FLUX 3.1 answered a transparent-background draft with a free
        400 'does not support: background.' The request drops that field and retries once."""
        import urllib.error

        class Refuses(FakeOpener):
            def open(self, req, timeout=None):
                body = json.loads(req.data.decode())
                if "background" in body:
                    self.bodies.append(body)
                    raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(json.dumps(
                        {"error": {"message": "Black Forest Labs FLUX 3 Image does not support: background."}}).encode()))
                return super().open(req, timeout)

        op, logged = Refuses(), []
        res = orim.generate("a hen", api_key="k", model="black-forest-labs/flux-3-1-image", n=2,
                            background="transparent", opener=op, log=logged.append)
        self.assertEqual(len(res.images), 2)
        self.assertEqual(["background" in b for b in op.bodies], [True, False, False])
        self.assertIn("NOT be transparent", logged[0])

    def test_unsupported_parser_drops_only_safe_fields(self):
        self.assertEqual(orim.unsupported_fields("X does not support: background, seed."), ["background", "seed"])
        self.assertEqual(orim.unsupported_fields("X does not support: prompt"), [])
        self.assertEqual(orim.unsupported_fields("HTTP 400: rate limited"), [])

    def test_cap_stops_further_requests(self):
        op = FakeOpener(cost=0.20)
        res = orim.generate("x", api_key="k", model="openai/gpt-image-2.6-flare", n=4,
                            max_usd=0.35, opener=op)
        self.assertEqual(len(op.bodies), 2)            # 0.20, 0.40 >= cap -> stop
        self.assertIn("stopped", res.usage)

    def test_references_become_data_urls(self):
        op = FakeOpener()
        orim.generate("edit", api_key="k", model="google/gemini-nano-banana-3", references=[PNG], opener=op)
        ref = op.bodies[0]["input_references"][0]["image_url"]["url"]
        self.assertTrue(ref.startswith("data:image/png;base64,"))

    def test_signed_url_must_be_https(self):
        with self.assertRaises(orim.ImagesError):
            orim._fetch("http://example.com/x.png", 5)


class TestJobRouting(unittest.TestCase):
    def _job(self, model, n=2, quality="high"):
        return jobs.create(kind="generate", prompt="p", label="t", brand=None, template=None, vars={},
                           model=model, n=n, size="1024x1024", quality=quality, background="auto")

    def test_openrouter_job_records_billed_cost(self):
        man = self._job("black-forest-labs/flux-3-1-image", n=2, quality="low")
        fake = orim.ImageResult(images=[PNG, PNG], revised_prompts=[None, None],
                                usage={"provider": "openrouter", "cost_usd": 0.015})
        with mock.patch.object(config, "spend_guard_refusal", return_value=None), \
                mock.patch.object(orim, "generate", return_value=fake) as g:
            out = jobs.run(man["id"], api_key="k")
        self.assertEqual(out["status"], "done", out.get("error"))
        self.assertEqual(out["cost_usd"], 0.015)
        self.assertEqual(g.call_args.kwargs["max_usd"], config.MAX_JOB_USD)

    def test_no_alpha_model_renders_on_a_matte_and_keys_it(self):
        man = jobs.create(kind="generate", prompt="Sticker isolated on a transparent background.", label="t",
                          brand=None, template=None, vars={}, model="black-forest-labs/flux-3-1-image", n=1,
                          size="1024x1024", quality="low", background="transparent")
        fake = orim.ImageResult(images=[PNG], revised_prompts=[None], usage={"provider": "openrouter", "cost_usd": 0.0075})
        with mock.patch.object(config, "spend_guard_refusal", return_value=None), \
                mock.patch.object(orim, "generate", return_value=fake) as g, \
                mock.patch("portrender.matte.key", return_value=True) as k:
            out = jobs.run(man["id"], api_key="k")
        sent = g.call_args.args[0]
        self.assertNotIn("transparent", sent.lower())
        self.assertIn("#00B140", sent)
        self.assertEqual(g.call_args.kwargs["background"], "auto")
        self.assertEqual(out["prompt"], "Sticker isolated on a transparent background.")   # what was asked
        self.assertEqual(out["sent_prompt"], sent)
        self.assertEqual((out["matte"]["keyed"], out["matte"]["of"]), (1, 1))
        self.assertEqual(k.call_count, 1)
        # a model with real alpha is left alone
        man = jobs.create(kind="generate", prompt="Sticker isolated on a transparent background.", label="t",
                          brand=None, template=None, vars={}, model="openai/gpt-image-2.5-flare", n=1,
                          size="1024x1024", quality="low", background="transparent")
        with mock.patch.object(config, "spend_guard_refusal", return_value=None), \
                mock.patch.object(orim, "generate", return_value=fake) as g:
            out = jobs.run(man["id"], api_key="k")
        self.assertEqual(g.call_args.kwargs["background"], "transparent")
        self.assertNotIn("matte", out)
        # a free-form prompt that asks for it gets the parameter on an alpha model
        man = jobs.create(kind="generate", prompt="Hens. Background: fully transparent.", label="t",
                          brand=None, template=None, vars={}, model="openai/gpt-image-2.5-flare", n=1,
                          size="1024x1024", quality="low", background="auto")
        with mock.patch.object(config, "spend_guard_refusal", return_value=None), \
                mock.patch.object(orim, "generate", return_value=fake) as g:
            jobs.run(man["id"], api_key="k")
        self.assertEqual(g.call_args.kwargs["background"], "transparent")

    def test_estimate_over_cap_refuses_before_any_call(self):
        man = self._job("openai/gpt-image-2.6-flare", n=10)       # ~$2.00 > cap? 10 x 0.20 = 2.00
        with mock.patch.object(config, "MAX_JOB_USD", 1.0), \
                mock.patch.object(config, "spend_guard_refusal", return_value=None), \
                mock.patch.object(orim, "generate") as g:
            out = jobs.run(man["id"], api_key="k")
        self.assertEqual(out["status"], "error")
        self.assertIn("per-job cap", out["error"])
        g.assert_not_called()

    def test_tripped_spend_guard_refuses(self):
        man = self._job("qwen/qwen-image-3-pro", n=1)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "spend-guard.json"
            f.write_text(json.dumps({"armed": True, "tripped": True, "trip_reason": "daily cap"}))
            with mock.patch.object(config, "SPEND_GUARD_FILE", f), mock.patch.object(orim, "generate") as g:
                out = jobs.run(man["id"], api_key="k")
        self.assertIn("spend guard is tripped", out["error"])
        g.assert_not_called()

    def test_missing_guard_file_is_not_a_refusal(self):
        with mock.patch.object(config, "SPEND_GUARD_FILE", Path("/nonexistent/spend-guard.json")):
            self.assertIsNone(config.spend_guard_refusal())

    def test_missing_openrouter_key_names_the_right_variable(self):
        man = self._job("qwen/qwen-image-3-pro", n=1)
        with mock.patch.object(config, "openrouter_key", return_value=None):
            out = jobs.run(man["id"])
        self.assertIn("OPENROUTER_API_KEY", out["error"])


if __name__ == "__main__":
    unittest.main()
