# OpenRouter for portrender, and portrender inside Tinker (2026-12-08)

Research, what was built, and a phased plan. Every price here was read on
2026-12-08 from OpenRouter's live API (`/api/v1/images/models/*/endpoints`,
`/api/v1/videos/models`, `openrouter.ai/openapi.json`), not from memory. Prices
move; re-read before you rely on them.

## 1. Does portrender benefit? Yes, for four reasons

1. **It can render at all.** `config.py` records (2026-09-23) that the OpenAI account
   has no credits, so the house default `gpt-image-2.5-flare` has never produced an
   image. The fleet's OpenRouter account already carries credit, and Tinker's spend
   guard already caps it. *The no-credits note is 2.5 months old and was not
   re-checked.*
2. **The same model is there.** `openai/gpt-image-2.5-flare`, `-2.6-flare` and
   `-2.6-sunburst` are all on OpenRouter. Switching the route loses no quality.
3. **It records real costs.** OpenRouter returns `usage.cost` per request, so each job
   now records `cost_usd` as billed. That answers half of PR-1, which was blocked on
   having no real cost data.
4. **Each job can use the model that fits it.** About 70 image models sit behind one
   key, so each job can pick the strongest fit (table below).

## 2. The "$0.003" figure, corrected

**No high-quality model outputs an image for $0.003.** The catalog shows `0.003` on
two models, and in both it is an *input* price, not an output price:

- `qwen/qwen-image-3-pro`: $0.003 per **input reference image**. Output is $0.04 at 1K
  and $0.075 at 2K.
- `bytedance-seed/seedream-5-0-pro`: `"image": 0.003` is also an input price. Output
  is $0.045.

The cheapest real outputs cost $0.007–0.0075 per image, about 2.5× the figure that
was hoped for, and still very cheap: **100 drafts cost about $0.75.**

## 3. Image models worth using (price per output image)

| Model | Per image | Use it for |
|---|---|---|
| `recraft/recraft-v4.1-flash` | $0.007 | cheapest text-to-image; no edits |
| `black-forest-labs/flux-3-1-image` | **$0.0075** low-1K · $0.015 high-1K | **`--draft` default**: exploring prompts, 10 reference images |
| `black-forest-labs/flux-3-image-klein` | $0.009 (1K) | fast drafts with edits |
| `bytedance-seed/seedream-5-5` | $0.02 · $0.035 hi-res | transparent backgrounds (merch), 10 refs |
| `qwen/qwen-image-3-pro` | $0.04 (1K) · $0.075 (2K) | small text down to ~10 px: labels, signage |
| `google/gemini-nano-banana-3` | ~$0.04 (token-billed, *estimate*) | mascot or character consistency, 14 refs (PR-5) |
| `recraft/recraft-v4.1-vector` | $0.08 | **SVG output**: print-ready line art for tee-empire |
| `openai/gpt-image-2.6-flare` / `-2.5-flare` | ~$0.13 high 1024 (token-billed at $30/M output, *estimate*) | today's house default, now reachable |

Token-billed prices are estimates until the first real job records `cost_usd`.

## 4. What was built (uncommitted working tree, pop-os)

- `portrender/openrouter_images.py`: stdlib client for `POST /api/v1/images`.
  - Sends one image per request in a loop: some providers reject `n>1`, and the loop
    can stop at the cap.
  - Sizes: `openai/*` models get exact pixels. Every other model gets a `resolution`
    tier plus an `aspect_ratio`, because xAI and Sourceful reject pixel sizes.
  - Edits send reference images as `input_references` data URLs.
  - Signed output URLs must be https, and the API key is never sent to them.
  - `probe` calls `GET /key`, which costs nothing.
- **Routing**: any model name containing a `/` goes to OpenRouter. Bare names still go
  to OpenAI directly.
- **Spend controls**, applied only to OpenRouter jobs:
  - A pre-flight estimate is checked against `PORTRENDER_MAX_JOB_USD` (default $2).
  - The real cost is checked again between images.
  - If Tinker's `data/spend-guard.json` exists and reads *tripped*, the job is
    refused. If the file can't be read, the job is also refused (fail closed).
- `render --draft` (also accepted by `edit`): FLUX 3.1 at low quality, n=1, about
  $0.0075.
- `doctor --probe` reports the OpenRouter key and its usage. The UI header shows
  both keys. `costs` reports `billed_usd`.
- 13 new offline tests (34 total, all pass, no network).

**Not done (blocked on jimmer).** Nothing has rendered live yet. To start, add
`OPENROUTER_API_KEY=` to `/app/portrender/.env` (ideally a dedicated key with its own
credit limit), then run:

    python3 -m portrender doctor --probe
    python3 -m portrender render --draft -p "Madd Hatchery hen mascot, flat tee art"

The hub's key was deliberately not borrowed. The hub's `.env` stores it as
`OPENAI_API_KEY`, so loading that file would shadow portrender's real OpenAI key.

## 5. Video on OpenRouter — built in portrender (rule changed 2026-12-08)

jimmer changed the rule on 2026-12-08: OpenRouter video lives in portrender as a switchable
engine and the planned HeyGen successor. Reason: the OpenRouter key portrender holds for
images can call `/videos` whatever repo the code is in. The protection is therefore on the
key and the request, not on the repo:

1. a **dollar limit set on the key at OpenRouter**, enforced server-side even if our code is wrong;
2. Tinker's spend guard (refuse while tripped);
3. `PORTRENDER_MAX_VIDEO_USD` (default $3) per clip, checked before submit;
4. an explicit confirm on every clip (`--confirm` or a UI dialog showing the price). If the real
   voice track runs much longer than the text estimate, the job stops and asks again.

Social and HeyGen keys stay in clemtock.

**API.** `POST /api/v1/videos` returns a job id; portrender polls it and downloads the MP4 from
`/videos/{id}/content`. The API key is only ever sent to an `openrouter.ai` https host.
Estimates come from `/videos/models` `pricing_skus`, which are exact per-second prices.
Token-billed models fall back to a high $0.30/s, so a model with unknown pricing can't look cheap.

| Command | What it does | Example (estimates from today's live catalog) |
|---|---|---|
| `video -c jimmer --engine openrouter -t "…"` | Chatterbox voice (free, via clemtock) + character photo → `heygen/heygen-avatar-6-turbo` | 11 s at 1080p ≈ **$0.55** |
| `video … --model heygen/avatar-iv` | same, Avatar IV | 3 s ≈ $0.15 |
| `clip -p "…" [--from JOB:N]` | b-roll or image-to-video, default `google/veo-3.1-lite` | 6 s at 720p silent ≈ **$0.18** |
| `clip … --model x-ai/grok-imagine-video-1.5-lite --resolution 480p` | cheapest named model | 5 s ≈ $0.10 |

Without `--confirm`, these commands print the estimate and exit; no job is created and nothing
is spent. `PORTRENDER_VIDEO_ENGINE` stays `heygen` until the bake-off.

**Verified live 2026-12-08** (portrender's key, $0.1275 spent in total):
- FLUX 3.1 `--draft`: billed exactly $0.0075, 4.5 s. Output was 1000×1000, not 1024.
- Veo 3.1 Lite: 4 s at 720p, image-to-video from that draft, billed exactly $0.12, about 50 s
  end to end. The base64 `data:` first frame **was accepted**.
- Gotcha: Veo Lite only offers 16:9 and 9:16, so a square still gets black side bars. Use
  `--aspect 9:16` with a portrait still, or crop or pad it first.

**Still unverified:**
- `data:` **audio** for the HeyGen avatar models;
- how the HeyGen avatar models treat the `prompt` field sent alongside the audio
  (`PORTRENDER_TALKING_DIRECTION`);
- cartoon mascots on photo-avatar models.

| Model | 480p | 720p | 1080p | Notes |
|---|---|---|---|---|
| `heygen/heygen-avatar-6-turbo` | – | – | $0.05 | photo + audio → lip-sync (HeyGen direct talking-photo: $0.019/s) |
| `x-ai/grok-imagine-video-1.5-lite` | $0.02 | $0.03 | $0.14 | 1–15 s |
| `google/veo-3.1-lite` | – | $0.03 silent · $0.05 audio | $0.05 · $0.08 | 4/6/8 s |
| `alibaba/wan-3.0` | $0.05 | $0.10 | $0.20 | 2–30 s |

### HeyGen phase-out
1. ✅ **Step 1 (2026-12-08):** the `openrouter` engine and `clip` command, switchable; HeyGen
   stays the default. 53 offline tests.
2. ✅ **Side-by-side test, run 2026-12-08.** Results below.
3. ⏸ **On hold (2026-12-09):** HeyGen direct stays the engine for Jimmer and Trish; OpenRouter remains switchable.
4. After about 30 days unused, remove HeyGen's key and `providers/heygen.py` from clemtock.

## 6. portrender as Tinker's image and video tab: a phased, multi-agent plan

**Design rules carried over:**

- portrender stays the **only** render implementation; Tinker is a client.
- Tinker core stays loopback and read-only, and its only write is
  `queue_for_hermes` → approval gate.
- One OpenRouter spend guard governs chat, images and video.
- Publishing remains a gated action (fleet rule 5).

| Phase | What ships | Spend | Agents |
|---|---|---|---|
| **0 — done** | portrender OpenRouter backend, cap, guard check, `--draft` | per job ≤ $2 | — |
| **1 — see it** ✅ 2026-12-09 ([tinker#10](https://github.com/jimmershere/tinker/pull/10), reads pop-os from disk) | `tinker-control` gains read-only `portrender_jobs` / `portrender_costs` tools. The Tinker page gets an **Images** tab showing the gallery through a core proxy (the page's CSP is self-only) | $0 | none |
| **2 — ask for it** ✅ 2026-12-09 (tinker#11; drafts on policy under **$20/day**, finals need ✅, a fixed runner instead of Hermes) | `request_render(brand, template, vars, tier, n)` → `queue_for_hermes` → Discord ✅ → Hermes runs `portrender render`. Draft tier by default | ≤ cap/job; daily image budget | Hermes = runner |
| **3 — review in Tinker** ✅ review half 2026-12-09 (tinker review PR; approve/reject/star run portrender's own `review` CLI, page-only; edit-from-image goes through the same gate and budget as phase 2). **Art Director** ✅ 2026-12-09 (tinker `core/artdirector.py`): Sonnet 5.5 under the hub's cloud guard, templates or free-form, concepts render as drafts straight away (jimmer's choices) | approve / reject / star / edit-from-image in the tab, through portrender's JSON API. Prompt composition moves from the Claude Code skill to a hub agent, which fleet rule 1 says is where agent capability belongs | as phase 2 | **Art Director** (brand TOML → prompt) |
| **4 — motion** ✅ built 2026-12-10 (tinker#15 merged into a stale branch, so it reached `main` only via [tinker#20](https://github.com/jimmershere/tinker/pull/20), 2026-12-12; live on pop-os from that branch: `request_video` + Talk… / ▶ / retry in the Images tab; every clip waits for a human ✅ with its price) | **Engine built in portrender (2026-12-08).** Approved stills → image-to-video (`first_frame`) → Chatterbox voice → mux. Video jobs already exist as a portrender job kind, so they appear in the same tab | per clip ≤ cap, `confirm=True` | **Motion** (clemtock) |
| **5 — pipeline** 🔨 2026-12-12 (tinker `core/pipeline.py`, [tinker#21](https://github.com/jimmershere/tinker/pull/21)). **Re-planned under the one-Hermes decision (2026-12-10): no swarm, no new agents** — a fixed pipeline over existing pieces, advanced by a loop in tinker-core | Art Director drafts 2–4 at $0.0075 → **Critic** (one Haiku vision call, JSON scores against the brand notes and a fixed issue list) → Tinker's rule, not the model's, picks the top draft scoring ≥ 6 with no hard issue (misspelled text, real person, trademark) → queued at final tier, **waits for a human ✅** → ⇪ **Hand-off** of an approved image runs `portrender export` (page-only click) | drafts in the $20/day budget; Critic under the cloud guard; final needs ✅ | none new: Art Director + Critic are model calls, not agents |

**Suggested first step:** a bake-off for PR-1. Run 6 models × 4 brand prompts × 1 image,
about $1–2 in total, and pick the house default by **cost per accepted image**.

## 7. Questions for jimmer (do not guess)

1. A dedicated OpenRouter key for portrender (recommended), or share the hub's key
   under its guard?
2. PR-1: point `PORTRENDER_MODEL` at `openai/gpt-image-2.5-flare` now (same model,
   funded route), or wait for the bake-off?
3. ~~Phase 2 draft budget~~ — answered 2026-12-09: yes, $20/day.
4. ~~Where video lives~~ — answered 2026-12-08: in portrender, switchable; HeyGen to be phased out.
5. PR-2: Tinker runs on pop-os. Should the Images tab read pop-os's portrender, or
   quasimodo's?


## 8. Side-by-side test results (2026-12-08)

**Decided 2026-12-09 (jimmer):** HeyGen direct stays the engine for Jimmer and Trish. Both
pipelines stay, so phase-out steps 3–4 are on hold. Michael (AU2) was retired the same day
(client discontinued). His art is archived in `/app/_fleet-backup/2026-12-09-michael/`, and his
HeyGen voice clone and avatar were deleted. His rows below are history.

**Setup.** One Chatterbox voice track per character (free, ~50 s of CPU each), used
unchanged by every engine. Jimmer and Michael were voiced sentence by sentence so the
pauses sound natural. All three characters are illustrated caricatures.
Comparison videos: `data/bakeoff/compare/<character>-3way.mp4`.

| | HeyGen direct (clemtock) | Avatar 6 Turbo via OpenRouter |
|---|---|---|
| Price | $0.24–0.31 per clip (~$0.035/s; HeyGen wallet) | **$0.342–0.404 per clip** ($0.05/s, billed exactly as estimated) |
| Render time | 71–105 s | 46–61 s |
| Output | 1080×1920, 9:16, ready for social | 1088×1088 from the portrait crop (it follows the input's shape), or 1088×1632 from full-body art. Needs padding or composing to reach 9:16 |
| Motion follows speech (crude proxy\*) | Jimmer 0.41 · Michael 0.40 · Trish 0.26 | Jimmer **0.50** · Michael 0.39 · Trish **0.10** |
| Setup per character | a cached photo upload (~$1.32 when the art changes) | none; the photo goes with each request |

\*Correlation between motion in the face area and voice loudness, best within ±120 ms.
It only measures whether movement follows speech, not whether the mouth shapes are right,
so treat it as a pointer to what to watch.

**What the test found and fixed:**
- **Avatar 6 rejects `aspect_ratio`/`size`** (a free 400). portrender now sends only the
  fields a model lists in its catalog entry.
- **Avatar IV only takes https audio URLs**: no embedded audio (a free 400). It was left out
  of this round. Using it means hosting a temporary public file.
- **Transparent art shows hidden pixels.** Jimmer's PNG hides a painted checkerboard under
  its transparent area, and the video model drew it. Transparent PNGs are now flattened
  onto `PORTRENDER_TALKING_BG`.
- **Framing decides how good it looks.** With full-body art the face was about 1/8 of the
  frame. portrender now sends the same head-and-shoulders crop that HeyGen direct gets
  (`--framing portrait`, the default).
- **Re-posing.** With a generic direction the model changed Jimmer's hands. The default
  direction now asks it to keep the pose, which worked on the re-run.
- **A timeout cost one download, not money.** A 190 s CLI timeout killed the Michael HeyGen
  run after HeyGen had already started and billed it. The finished video was recovered with
  a read-only `GET /v3/videos`, so it was billed once. HeyGen direct can take over 100 s:
  give it a long timeout.

**Spend.** OpenRouter $2.33 in total, including the earlier $0.13 tests, the full-body
runs and two free 400s. HeyGen $0.84 (wallet $57.72 → $56.88).

**Verdict: not a clear win yet, so HeyGen direct stays the default.**
- Avatar 6 Turbo is faster, needs no uploads, keeps the character on-model, and matches or
  beats HeyGen on Jimmer and Michael.
- It is about 40% dearer per second and returns square video.
- It did clearly worse on Trish, the busiest image (glasses, hair, hen).

The deciding factor is how the clips look and sound to jimmer.

**Decided 2026-12-10 (jimmer): HeyGen first, OpenRouter as the fallback.** When a HeyGen
job fails, portrender prices a retry on `PORTRENDER_FALLBACK_MODEL` (default Avatar 6
Turbo) and records it on the job. Nothing runs until someone clicks the retry button
(UI, or Tinker) or runs `portrender retry JOB --confirm`. A HeyGen outage must not spend
OpenRouter money without a human seeing the price. Each failed job can be retried once.
