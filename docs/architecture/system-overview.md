# System overview

> AI Content Generation Harness · architecture blueprint · draft 0.1 · reviewed 22 December 2026

## Purpose

This document explains what the harness is, which hardware it must run on, and which parts run locally, on free hosted services or on optional paid services. It also records the technology decisions, the capacity it can reach and the limits it will not get past. Read it first. The other documents go deeper into one part each.

## The system in one paragraph

A content team member fills in a campaign brief in the **Content Studio**. The harness loads that company's **brand profile** and asks a small local language model to write a **content plan**: hooks, captions, hashtags, image prompts and a four-scene storyboard, as structured JSON. A background **Job Worker** then builds each deliverable. Static posts are AI backgrounds or product photos with the logo and text laid on top by a template. 20-second reels are four animated scenes with a synthetic voiceover, subtitles and licensed music, joined by FFmpeg. Automated checks catch broken files, wrong sizes, missing logos and timing errors. A person reviews, edits and approves every piece before it is downloaded. The harness never publishes to social media itself.

## Scope of the first version (MVP)

| In scope | Out of scope for the MVP |
|---|---|
| Multiple companies, each with a brand profile | Automatic posting to Facebook, Instagram, LinkedIn, YouTube or TikTok |
| English and Bangla copy, captions, hashtags and scripts | AI-generated video clips (needs a discrete GPU or a paid service) |
| Social images, promotional graphics and posters from templates | Multi-user accounts and permissions (single local team at first) |
| 20-second vertical reels, 1080 × 1920 MP4 | Running on a server or in the cloud |
| Review, edit, regenerate, approve, download | Analytics on post performance |
| Asset library of approved content | Paid APIs as a hard dependency |

## Hardware reality

The target machine, measured on 22 December 2026: Lenovo ThinkPad X13 Gen 1, Intel Core i5-10310U (4 cores, 8 threads, 15 W laptop CPU), 16 GB RAM, Intel UHD Graphics (integrated, no NVIDIA GPU), about 104 GB free disk.

| Workload | On this laptop | Verdict |
|---|---|---|
| 3–4B language model, 4-bit, on CPU | about 6–10 tokens per second (estimate) | Works. Planning runs as a background task. |
| Ollama on the Intel integrated GPU | Ollama's Vulkan backend is experimental; UHD 620-class GPUs expose Vulkan 1.3 | Optional experiment. The design assumes CPU only. |
| Stable Diffusion 1.5 + LCM on CPU, 512 px | about 30–90 s per image (estimate) | Fallback only. Lower quality than hosted models. |
| SDXL, FLUX or similar locally | Needs more RAM and time than this machine has | Not supported locally. |
| AI video models (Wan, LTX-Video and similar) | Need a discrete GPU with large video memory | Not supported locally. Optional paid upgrade. |
| Piper TTS | Faster than real time on CPU | Works. |
| FFmpeg, 20 s at 1080 × 1920 | about 2–5 minutes with libx264 (estimate) | Works. Intel Quick Sync encoding may be faster; to be verified. |
| HTML template to PNG in a headless browser | about 1–3 s per image | Works. |

Estimates are planning numbers. Phase 0 of the [roadmap](../roadmap.md) measures them on the real machine before anything is built on top of them.

## Processing tiers

Every capability has a path that works with no internet and no money. Hosted and paid services only make things faster or better.

```mermaid
flowchart LR
    %% Which capability runs where, and the optional upgrade for each. Explained in docs/architecture/system-overview.md
    subgraph LOCAL["Completely local · free · always available"]
        text["Copy, captions, scripts<br/>Ollama · Qwen3 4B"]
        voice["Voiceover<br/>Piper TTS"]
        layout["Layouts and typography<br/>Template Renderer"]
        video["Reel assembly<br/>FFmpeg"]
        backup["Backup visuals<br/>templates · uploads · local CPU model"]
    end

    subgraph FREE["Free hosted · daily or monthly limits"]
        img["AI scene images<br/>Cloudflare Workers AI · Hugging Face"]
    end

    subgraph PAID["Optional paid upgrades · off by default"]
        pimg["Higher-quality image models"]
        pvid["AI-generated video clips"]
        pvoice["Premium Bangla voices"]
        pgpu["Rented GPU running ComfyUI"]
    end

    img -. "quota used or offline" .-> backup
    img -. "upgrade" .-> pimg
    video -. "upgrade" .-> pvid
    voice -. "upgrade" .-> pvoice
    backup -. "upgrade" .-> pgpu

    classDef ailocal fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20
    classDef hosted fill:#FFF3E0,stroke:#E65100,color:#BF360C,stroke-dasharray:5 5
    classDef paid fill:#FBE9E7,stroke:#BF360C,color:#3E2723,stroke-dasharray:2 3

    class text,voice,layout,video,backup ailocal
    class img hosted
    class pimg,pvid,pvoice,pgpu paid
    style LOCAL fill:#F5FBF5,stroke:#2E7D32
    style FREE fill:#FFFBF5,stroke:#E65100,stroke-dasharray:6 4
    style PAID fill:#FFF8F6,stroke:#BF360C,stroke-dasharray:2 3
```

| Capability | Completely local (default) | Free hosted, with limits | Optional paid upgrade |
|---|---|---|---|
| Copy, captions, hashtags, scripts | Ollama + Qwen3 4B | Hosted LLM free tiers exist, but are off by default because client briefs would leave the machine | Hosted LLM API |
| AI scene images | Local CPU Generator (slow) or no-AI template backgrounds | Cloudflare Workers AI (FLUX.1 schnell) within the daily free allocation; Hugging Face Inference Providers with small monthly credits | Pay-per-image providers or a rented GPU running ComfyUI |
| Product images | Uploaded photos, local background removal | — | — |
| Typography, logo, layout | Template Renderer | — | — |
| Voiceover | Piper TTS (English; Bangla voice pending license and quality checks) | Azure AI Speech free tier has Bangla (bn-BD) voices; whether they count against the free allowance is unconfirmed | Premium hosted voices |
| Subtitles | Built from the script and the measured voice timing | — | — |
| Reel assembly | FFmpeg | — | — |
| AI video clips | Not possible on this hardware | Not reliable enough to plan on | Paid video generation APIs |

**About "free"**: free tiers are set by each provider and change. At the time of writing, Cloudflare gives every account 10,000 Workers AI "neurons" per day, reset at 00:00 UTC. Free Workers plans get errors rather than charges when the allocation runs out. Hugging Face lists $0.10 of monthly Inference Providers credit for free users, "subject to change". Neither is unlimited or guaranteed to stay. The harness tracks its own usage per provider, so the Studio can show what is left. It also treats every hosted provider as something that can disappear tomorrow.

## Technology stack review

The brief proposed a stack. Here is each piece checked for fit with this machine, with Windows and with its license. License facts were checked on 22 December 2026. Confirm them again before a commercial release.

| Area | Proposed | Decision | License | Reason |
|---|---|---|---|---|
| Frontend | Next.js, TypeScript, Tailwind CSS | Keep | MIT | Run a production build locally (`next build` then `next start`); development mode uses noticeably more RAM. |
| Backend | Python, FastAPI | Keep | MIT | Async API; Pydantic models double as the JSON schemas the LLM must fill. |
| Text generation | Ollama + Qwen3 4B, 4-bit | Keep as the default | Ollama: MIT. Qwen3-4B: Apache-2.0 | Qwen3 was pretrained on 119 languages and dialects according to its authors. Bangla quality at 4B is unproven, so Phase 0 tests it. Thinking mode is turned off for speed. |
| Text generation, alternative | Llama 3.2 3B | Keep only for English-only brands | Llama 3.2 Community License: commercial use allowed, with an Acceptable Use Policy and a clause for companies above 700 million monthly users | Officially supports 8 languages; Bangla is not one of them. |
| Image generation | Hosted open-weight demos | **Change** to a provider chain: Cloudflare Workers AI → Hugging Face Inference Providers → Local CPU Generator → template background | FLUX.1 [schnell]: Apache-2.0. Each service's own terms also apply. | Public demo Spaces have no service guarantee, share quotas and can change or vanish. They are fine for experiments, not for a production queue. |
| Local image generation | (not proposed) | **Add** as an optional fallback: ComfyUI in CPU mode, or FastSD CPU | ComfyUI: GPL-3.0. FastSD CPU: MIT. SD 1.5 weights: CreativeML OpenRAIL-M | Free and offline, but slow. Runs as a separate process behind the same adapter interface, so a rented GPU can replace it later. |
| Image processing | Pillow | Keep for raster work only | MIT-CMU (HPND) | Pillow needs libraqm plus a separately installed FriBiDi DLL on Windows to shape Bangla correctly. Text is therefore drawn by the Template Renderer instead. |
| Typography and layout | (not proposed) | **Add** the Template Renderer: Playwright driving the installed Microsoft Edge | Playwright: Apache-2.0 | A browser shapes Bangla conjuncts correctly. HTML/CSS templates are easy for designers to edit. Using the installed Edge avoids a separate Chromium download. |
| Voice | Piper TTS | Keep for English; first candidate for Bangla, pending checks | Engine: the active fork (OHF-Voice/piper1-gpl) is GPL-3.0; the original MIT repository was archived in October 2025. Each voice has its own license. | Fast on CPU. A Bangla voice (bn_BD) exists in the official voice collection. A mirror reports it as CC BY-SA 4.0; confirm on the official model card before commercial use. |
| Video | FFmpeg | Keep | LGPL-2.1+; GPL when built with libx264 | One tool for motion, transitions, mixing and encoding. |
| Video helper | MoviePy (optional) | Leave out of the MVP | MIT | FFmpeg filter graphs are faster and lighter; MoviePy would add a second layer to debug. |
| Speech recognition | faster-whisper | Optional, off the critical path | MIT (Whisper weights: MIT) | Subtitles come from the known script and measured voice timing, which is exact. Whisper is kept for uploaded voiceovers and for an optional "audio matches script" check. |
| Database | SQLite, later PostgreSQL | Keep | SQLite: public domain. PostgreSQL License | Use WAL mode so the API and the worker can work at the same time. |
| Background jobs | SQLite-backed worker, later Redis + BullMQ or Celery | Keep the SQLite worker; **change** the upgrade path | — | BullMQ is primarily a Node.js library. Celery has not officially supported Windows since version 4.0 (only the solo and threads pools work). RQ has no native Windows worker. Upgrade instead to a PostgreSQL-backed queue, or run Celery and Redis on Linux or WSL2 when the system moves to a server. |

**GPL note**: Piper (current fork), ComfyUI and GPL builds of FFmpeg run as separate programs the harness calls. That is unproblematic for in-house use. If the company ever ships the harness to clients, the GPL terms of those components apply to that distribution; get a legal review first.

## Capacity for 10–30 assets a day

Example day: 10 campaigns, producing 20 static images, 10 reels and their captions. That is 30 assets.

| Step | Count | Time each (estimate) | Total |
|---|---|---|---|
| Content planning (Qwen3 4B, about 1,500 output tokens) | 10 | 3–5 min | 30–50 min |
| Hosted AI images (posts + 4 scenes per reel) | 60 | about 10 s | about 10 min |
| Template renders (posts, scenes, subtitle cards) | about 200 | 1–2 s | about 5 min |
| Voice lines | 40 | a few seconds | 1–2 min |
| Reel composition | 10 | 2–5 min | 20–50 min |
| Automated QC | 30 | 5–10 s | about 5 min |
| **Machine time** | | | **about 1.2–2 hours** |

That fits comfortably in a working day as a background queue while people review finished work. If hosted images are unavailable, the Local CPU Generator adds roughly 30–90 minutes for 60 images. Template backgrounds add almost nothing.

**Free image allocation check**: Cloudflare publishes FLUX.1 schnell rates of 4.8 neurons per 512 × 512 tile and 9.6 neurons per step. A 1024 × 1024 image at 4 steps costs 4 × 4.8 + 4 × 9.6 = 57.6 neurons. That gives about 170 images in the 10,000-neuron daily allocation. The 60 images above use about 3,500. Rates can change; the harness reads its own usage log rather than trusting this table.

## Memory budget

| Process | RAM while active (estimate) |
|---|---|
| Windows 11, background apps, browser with the Studio open | 5–7 GB |
| Next.js production server | 0.2–0.5 GB |
| FastAPI API Server + Job Worker | 0.2–0.4 GB |
| Ollama with Qwen3 4B, 4-bit, 8k context | 3–4 GB while loaded |
| Template Renderer (headless Edge) | 0.3–0.6 GB |
| FFmpeg rendering 1080 × 1920 | 0.3–1 GB |
| Local CPU Generator, SD 1.5 (optional) | 3–5 GB, only while Ollama is unloaded |

Normal peak is about 11–13 GB, which fits in 16 GB. The Job Worker enforces the one rule that keeps it that way: the local image model and the language model are never loaded at the same time. Before local image generation it asks Ollama to unload the model (`keep_alive: 0`). It also checks free RAM before any heavy task.

## Key design decisions

1. **Plan, then render.** The language model only writes structured JSON. Deterministic code turns that plan into pixels, audio and video. A model never edits a file directly.
2. **AI paints backgrounds; code sets brand-critical elements.** Logos, headlines, prices, phone numbers and Bangla text never come out of an image model. They are placed by templates from the brand profile, so they are always exact.
3. **Every generative step has a fallback that needs no AI.** These are template backgrounds, uploaded photos, on-screen text instead of voice, and manual copy instead of LLM copy. The harness stays useful when every model or service is down.
4. **Providers sit behind adapters.** Swapping Cloudflare for a rented GPU, or Piper for a hosted voice, is a configuration change, not a rewrite.
5. **Separate local processes.** Studio, API Server, Job Worker and Ollama run as separate processes. A crashed render cannot take the Studio down.
6. **A durable queue with leases.** Tasks live in SQLite, are claimed with a time-limited lease and are safe to retry. Expensive outputs are cached by content hash, so retries and duplicates do not burn quota.
7. **A brand snapshot per job.** Each job stores the exact brand profile version it used, so any asset can be traced and reproduced.
8. **A bounded agent core.** Every action is a tool in the Tool Registry, every model call goes through the Model Gateway, every prompt is built within a token budget by the Context Manager, and the Guardrail Engine checks before and after each step. See [agent-core.md](agent-core.md).
9. **A human approves everything.** Nothing reaches the Asset Library without approval. There is no automatic publishing in the MVP.

## Inputs and outputs

| Inputs | Outputs |
|---|---|
| Campaign brief (company, brand, product, objective, audience, platform, language, content type, tone, message, call to action) | Approved images (PNG/JPEG) in platform sizes |
| Brand profile and brand assets (logo, colors, fonts, product photos, guidelines, past approved content) | Approved 20-second MP4 reels, 1080 × 1920 |
| Licensed music tracks with license records | Captions, hashtags and scripts as text |
| Optional: uploaded voiceover recordings | QC reports and provenance records for each asset |

## Component responsibilities

| Layer | Components | Responsibility |
|---|---|---|
| Frontend | Content Studio | Briefs, brand profiles, live job status, preview, edit, approve, download |
| Backend | API Server, Brand Context Builder, Orchestrator, Job Queue, Job Worker, Image Provider Router | Validate input, plan the work, run tasks durably, pick providers |
| Agent core | Tool Registry, Model Gateway, Context Manager, Guardrail Engine; Management Console in the Studio | Allowed actions, model choice, prompt budget, checks, settings and traces |
| Local AI engines | Ollama (Qwen3 4B), Piper TTS, faster-whisper (optional), Local CPU Generator (optional) | Text, voice, speech recognition, fallback images |
| Local processing | Template Renderer, Image Processor, Subtitle Builder, Video Composer (FFmpeg), QC Engine | Layout, image work, subtitles, video, checks |
| Hosted, optional | Cloudflare Workers AI, Hugging Face Inference Providers, paid providers | Faster, better AI images when allowed |
| Storage | SQLite, File Store, Asset Library | Records, files, approved content |

Every component is described in detail in [component-interaction.md](component-interaction.md).

## Error and fallback handling

| Failure | What the harness does |
|---|---|
| Ollama down | Planning tasks wait and retry, and the Studio shows "text engine offline". After the retries, the user can write the copy by hand in a prefilled form. |
| Hosted image provider down or out of quota | The next provider in the chain is used, ending with template backgrounds. |
| Voice fails | The next voice option is tried. Otherwise the reel is built with on-screen text and music only, and flagged in review. |
| Video render fails | One retry, then a simplified render (no motion effects), then the task fails with FFmpeg's error shown. |
| Low RAM or disk | Heavy tasks wait; the queue pauses with a visible reason. |

The full behaviour, including cancellation and duplicate submissions, is in [error-handling-workflow.md](../workflows/error-handling-workflow.md).

## Known limitations and risks

| Limitation | Impact | Mitigation |
|---|---|---|
| No local AI video | Reels are motion graphics built from stills, not generated footage | Strong templates and motion; paid video clips as an opt-in upgrade |
| 4B model writing quality, especially in Bangla | Copy needs human editing; long or subtle copy suffers | Short structured outputs, brand examples in the prompt, "locked text" fields the model must not change, mandatory human review |
| Bangla voice licensing and quality are unconfirmed | Bangla voiceover may not be usable commercially | Verify the Piper bn_BD voice card; alternatives in [reel-generation-workflow.md](../workflows/reel-generation-workflow.md); uploaded human recordings always work |
| Free hosted tiers are small and can change | Image generation may slow down or stop | Usage tracking, provider chain, local and template fallbacks |
| Prompts sent to hosted services leave the machine | Confidentiality of client campaigns | Per-brand data policy; product photos and briefs are never sent; only image prompts are |
| 4 CPU cores | One heavy task at a time; long queues on busy days | Lanes and priorities; batch work overnight |
| Windows specifics | Celery and RQ unsupported natively; FriBiDi for Pillow; FFmpeg build choice | SQLite worker; browser-based typography; pin one tested FFmpeg build |
| Music and image rights | Legal exposure | License record required per music track; provenance file per asset |

## Glossary

| Term | Meaning |
|---|---|
| CampaignBrief | What the user asks for: product, audience, platform, language, message, call to action |
| BrandProfile | Everything stored about one brand: logo, colors, fonts, voice, rules, examples |
| BrandContextPack | The trimmed slices of a brand profile handed to each engine for one job |
| ContentPlan | The LLM's structured JSON plan: concepts, copy, prompts, storyboard |
| Deliverable | One requested output, such as "Instagram post", "20-second reel" or "LinkedIn caption" |
| Job | One run of the harness for one campaign; contains tasks and deliverables |
| Task | One unit of background work, such as "render scene 2", with its own status and retries |
| Asset | One file belonging to a deliverable: PNG, WAV, SRT, MP4 |
| Lane | A resource class the worker uses to limit concurrency: llm, net, cpu, light |
| Tool | One registered action the harness may run, such as `image.background`, with schemas, limits and adapters |
| Recipe | The ordered list of tools for one deliverable type |
| Guardrail | A check that can stop, repair or flag a step |
| Context budget | The maximum prompt size for one model call, set for speed on this CPU |

## Sources (checked 22 December 2026)

- Qwen3 license and language coverage: [Qwen3 blog](https://qwenlm.github.io/blog/qwen3/), [Qwen3-4B model card](https://huggingface.co/Qwen/Qwen3-4B)
- Llama 3.2 license and languages: [Llama-3.2-3B-Instruct model card](https://huggingface.co/meta-llama/Llama-3.2-3B-Instruct), [NVIDIA model reference](https://docs.api.nvidia.com/nim/reference/meta-llama-3_2-3b-instruct)
- Piper engine and voices: [OHF-Voice/piper1-gpl](https://github.com/OHF-Voice/piper1-gpl/releases), [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices)
- Cloudflare Workers AI pricing and free allocation: [Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/)
- Hugging Face credits: [Inference Providers pricing](https://huggingface.co/docs/inference-providers/pricing), [Hugging Face pricing](https://huggingface.co/pricing)
- Pillow Bangla shaping on Windows: [Pillow: building from source](https://pillow.readthedocs.io/en/stable/installation/building-from-source.html)
- Ollama GPU support: [Ollama GPU docs](https://docs.ollama.com/gpu)
- Celery on Windows: [Celery concurrency docs](https://docs.celeryq.dev/en/latest/userguide/concurrency/index.html); RQ on Windows: [rq-win](https://pypi.org/project/rq-win/)
- Azure Speech free tier: [Azure Speech pricing](https://azure.microsoft.com/en-us/pricing/details/speech/)
