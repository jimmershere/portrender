# CLAUDE.md — portrender (`/app/portrender`)

Image render → review → hand-off automation for the Portwright ventures, on the
OpenAI Images API ("ChatGPT Images") **or OpenRouter's image API** (any `author/model`
slug, 2026-12-08 — [`docs/openrouter.md`](docs/openrouter.md)). Fleet context and constraints:
[`../CLAUDE.md`](../CLAUDE.md). Design: [`docs/DESIGN.md`](docs/DESIGN.md).
Running it on quasimodo: [`docs/quasimodo.md`](docs/quasimodo.md).
Agent workflow: [`.claude/skills/portrender/SKILL.md`](.claude/skills/portrender/SKILL.md).

## What is here

| | |
|---|---|
| Runtime | Python ≥ 3.11, **stdlib only** (pop-os has no pip). Pillow optional for thumbnails. |
| CLI | `python3 -m portrender …` — `render`, `edit`, `ls`, `approve/reject/star`, `export`, `serve`, `doctor` |
| Web UI | `portrender serve [--iface enp2s0 \| --host 127.0.0.1] [--port 3070]` — **loopback by default**; no auth, so `--iface` exposes it on exactly one NIC and `0.0.0.0` is never used. Keyboard-driven review |
| Prompts | `prompts/templates/*.toml` — 17 reusable templates; brand facts in `brands/*.toml` |
| Brands | `maddhatch`, `au2`, `icenstone`, `earl_biggers` |
| State | `data/renders/<job>/render.json` + PNGs. No database. `data/` is gitignored. |
| Tests | `python3 -m unittest discover -s tests -t .` (**66**, no network) · `scripts/smoke.sh` |
| Backends | `openai_images.py` (OpenAI direct, `OPENAI_API_KEY`) · `openrouter_images.py` (slug with `/`, `OPENROUTER_API_KEY`; records **billed** `cost_usd`; per-job cap `PORTRENDER_MAX_JOB_USD`, default $2; refuses while Tinker's spend guard is tripped). `render --draft` = FLUX 3.1 low, ~$0.0075/image. FLUX has no alpha: a job wanting transparency is rendered on a chroma-green matte and keyed with ImageMagick (`matte.py`, 2026-12-12; manifest `matte`, `sent_prompt`). Video: `video --engine openrouter` (HeyGen avatar via OpenRouter + free Chatterbox voice) and `clip` (b-roll / image-to-video, default Veo 3.1 Lite); both print the estimate and spend nothing without `--confirm`. HeyGen direct is the default engine for Jimmer and Trish (decided 2026-12-09 after the bake-off); a failed HeyGen job offers a **one-click, priced retry on OpenRouter** (`portrender retry JOB --confirm`, the UI button) — never automatic (2026-12-10) |
| Hand-offs | `export --to tee-empire` (inbox + `.empirespec.json`), `--to clemtock` (assets library), `--to au2` (merch masters), `--to dir` |

## Granted exception to fleet rule 1 — recorded, not hidden

Fleet rule 1 says no LLM/image API calls in application code. portrender's whole
job is calling `POST /v1/images/generations` and `/v1/images/edits`; jimmer asked
for exactly that on 2026-09-21 ("no restrictions related to integration with our
other products"). Scope of the exception: **the Images API only** — OpenRouter's
`POST /api/v1/images` counts (an image endpoint, not chat completions), and since
2026-12-08 so does `/api/v1/videos` (jimmer changed the video-credential rule). There is no LLM
call, no prompt-chain library, no agent loop in this repo — prompts are
deterministic templates, and the *thinking* happens in Claude Code via the skill.
If that ever changes, it is a design decision to raise, not a patch.

## Facts verified vs. assumed

- Model names (`gpt-image-2`, `gpt-image-2.5-sunburst`, `gpt-image-2.5-flare`, `gpt-image-1.5`,
  `gpt-image-1`, `gpt-image-1-mini`, `chatgpt-image-latest`) and parameters (`quality` low→max,
  custom sizes ÷16, `background=transparent`, `input_fidelity`) — **read from the OpenAI API
  reference on 2026-09-21**. Not exercised live: no key in the build sandbox.
- **OpenRouter request/response shapes and per-image prices were read from `openrouter.ai/openapi.json`
  and `/api/v1/images/models/*/endpoints` on 2026-12-08. **Verified live 2026-12-08** with portrender's own
  key (`OPENROUTER_API_KEY` in `.env`, $140/month limit set at OpenRouter): FLUX 3.1 draft billed $0.0075
  (came back 1000×1000, not 1024); Veo 3.1 Lite 4 s 720p image-to-video billed $0.12, and a base64
  `data:` first frame was accepted. Still unverified: `data:` audio for the HeyGen avatar models.
- **Prices in `config.PRICE_TABLE` are placeholders.** The UI's spend counter is an estimate. Fix
  the table (or `PORTRENDER_PRICE_JSON`) after the first real invoice.
- `/images/edits` is sent as multipart `image[]` — the shape gpt-image-1 accepted and tee-empire
  uses today. The reference now also documents a JSON `images:[{image_url}]` form; if multipart
  is ever rejected, switch `openai_images.edit` to that.
- Brand facts come from the maddhatch / au2 GitHub repos and tee-empire's `brand.yaml`s, cited in
  each TOML. `icenstone.grok.me` returned 403, so that brand is jimmer's brief only.
- The tee-empire sidecar fields (`prompt,text,font,color,placement`) were read from
  `core/ingest.py`; the extra `portrender`/`brand` keys are ignored by tee-empire today.

## Constraints (inherited — non-negotiable)

- **portrender orchestrates; it never publishes directly.** *(Amended 2026-09-24, jimmer
  confirming. Was: "Nothing here publishes … never add a `publish` verb".)*
  portrender is now the operator's single control surface: the approve button and the
  "send it" button live in this UI. What it must **never** do is hold a provider
  credential or call an external publishing API itself. It records the decision and
  triggers the venture that owns the credential — clemtock/PostBridge for social,
  tee-empire for Printify/Etsy, which keep their own `--live` gates.
  The reason is concrete: this web UI is **LAN-only with no auth** (next line). A social
  token behind an unauthenticated UI is the incident. Delegation keeps the blast radius
  at "can queue work" rather than "can post as the brand".
  **Video, amended 2026-12-08:** the `openrouter` engine (`openrouter_video.py`) calls
  OpenRouter `/videos` directly — the guard is the key's dollar limit at OpenRouter + the
  spend guard + `PORTRENDER_MAX_VIDEO_USD` (default $3) + an explicit `--confirm`/UI confirm.
  HeyGen and cartoon still go through clemtock:
  `portrender video` shells out to clemtock
  rather than importing a HeyGen key. Follow it for every publishing action.
- No auth, no multi-user, no Docker/k8s. `scripts/serve.sh` + a systemd *user* unit is the ceiling.
- Secrets only via env / `/app/portrender/.env` (the OpenAI key lives here, shared with clemtock) / `/app/tee-empire/.env`; `.env` is gitignored and excluded from the shiftmule push; a key in history is an incident.
- The fleet is **pop-os + quasimodo only**. There is no other render host; anything that names one is stale.
- Keep this file under 200 lines; put detail in `docs/`.

## Open questions — do not guess

Tracked as GitHub issues: <https://github.com/jimmershere/portrender/issues>.
PR-6 and PR-10…PR-14 live in `docs/local-ai-options.md` and
`../clemtock/docs/render-pipeline.md`; TE-10 (the `floor2` delete hazard) is
filed here because tee-empire has no repo.

| # | Question |
|---|---|
| [PR-1](https://github.com/jimmershere/portrender/issues/1) | Which model/quality is the house default once real cost data exists? (`PORTRENDER_MODEL`, `PRICE_TABLE`) |
| [PR-2](https://github.com/jimmershere/portrender/issues/2) | Does quasimodo hold the canonical `data/renders`, or does each host keep its own? (shiftmule scope excludes `data/` either way) |
| [PR-3](https://github.com/jimmershere/portrender/issues/3) | Should `au2` / `icenstone` become tee-empire brands (`scripts/onboard_brand.py`), so `--to tee-empire` routes to a real shop? |
| ~~PR-4~~ | **ANSWERED 2026-09-23 — published** to `jimmershere/portrender` (public). History was verified secret-free at blob level; `.env` was never tracked and `.env.example`'s only historical version has an empty `OPENAI_API_KEY=`. **Still NOT in `repo-sync.yml`**: `repo-guard.sh` exits BLOCK on two false positives (the gitignored working-tree `.env`, and `.env.example` matching its credential-path heuristic). An unattended nightly push must never be wired to a guard that returns BLOCK — fix the guard or keep publishing by hand. |
| [PR-5](https://github.com/jimmershere/portrender/issues/4) | Reference-image edits for mascot consistency need `brands/<slug>/` art checked in — is that OK for a public repo, or keep refs under `data/refs/`? |
