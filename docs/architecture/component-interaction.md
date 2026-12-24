# Component interaction

> AI Content Generation Harness · architecture blueprint · draft 0.1 · reviewed 22 December 2026

## Purpose

This document follows one campaign through the system call by call. It then describes every component: what it does, why it exists, what goes in and out, who it talks to, where it runs, what hardware it needs, what happens when it fails, and what it costs.

## One campaign, call by call

```mermaid
sequenceDiagram
    %% AI model and service interaction for one campaign. Explained in docs/architecture/component-interaction.md
    autonumber
    actor U as Content team
    participant S as Content Studio
    participant A as API Server
    participant Q as Job Queue (SQLite)
    participant W as Job Worker
    participant O as Ollama (Qwen3 4B)
    participant I as Image Provider Router
    participant P as Piper TTS
    participant F as FFmpeg
    participant C as QC Engine

    U->>S: Submit campaign brief
    S->>A: POST /campaigns/{id}/jobs with Idempotency-Key
    A->>Q: Insert job and plan task
    A-->>S: 202 Accepted with job_id
    S->>A: Open SSE stream for job events
    W->>Q: Claim plan task with lease
    W->>O: Chat request with JSON schema and BrandContextPack
    O-->>W: ContentPlan JSON
    W->>W: Validate schema and brand rules
    W->>Q: Insert image, reel and text tasks
    W->>I: Request scene backgrounds
    alt Hosted provider available
        I-->>W: Generated images
    else Quota used or provider error
        I-->>W: Local or template fallback images
    end
    W->>P: Synthesize one voice line per scene
    P-->>W: WAV files
    W->>F: Compose reel from scenes, voice, music, subtitles
    F-->>W: MP4 file
    W->>C: Run automated checks
    C-->>W: QC report
    W->>Q: Mark tasks succeeded
    A-->>S: Progress and preview events
    U->>S: Review and approve
    S->>A: POST /deliverables/{id}/approve
    A->>A: Copy files to Asset Library
```

What happens, in plain terms:

- **Steps 1–5**: the API Server records the job and returns at once. The Studio does not wait for generation. It listens to a live event stream instead, so closing the browser does not stop the work.
- **Steps 6–9**: the Job Worker claims the planning task and calls Ollama with a JSON schema. The model can only answer in the expected shape. The worker still validates the answer against the schema and the brand rules before trusting it.
- **Step 10**: the validated plan is expanded into image, reel and text tasks. Each has its own retries and status.
- **Steps 11–13**: image requests go through the Image Provider Router, which hides which provider actually answered. The fallback branch (step 13) is the normal path when the hosted quota is used up.
- **Steps 14–20**: voice, composition and checks run as separate tasks. If composition fails, the voice files are not regenerated.
- **Steps 21–24**: the Studio shows progress and previews; the person reviews and approves. Only then are files copied to the Asset Library.

## Interaction rules

1. The Content Studio talks only to the API Server.
2. The API Server never calls an AI engine and never runs a slow job. It writes to the database and returns.
3. Only the Job Worker calls engines, providers and media programs, and only by running a tool from the **Tool Registry**. A tool that is not registered, or is disabled, cannot run.
4. Engines are stateless. Every LLM call carries a prompt built by the **Context Manager** (brief, BrandContextPack, plan fragment, within a token budget) and goes through the **Model Gateway**.
5. Every file goes through the File Store, under a path recorded in SQLite. No component passes files to another in memory across processes.
6. Hosted services are reached only through an adapter that checks the brand's data policy and logs the call in PROVIDER_CALL.
7. The **Guardrail Engine** checks every tool call before it runs and every result after it, and records each decision other than a pass.

The Tool Registry, Model Gateway, Context Manager and Guardrail Engine are modules inside the Job Worker and API Server, so they do not appear as separate participants in the sequence above.

## Component catalog

Components are listed in the order a campaign meets them. The five agent-core components (Tool Registry, Model Gateway, Context Manager, Guardrail Engine and Management Console) are described with the same tables in [agent-core.md](agent-core.md). "Hardware" means the load on the target laptop (4-core i5, 16 GB RAM, integrated graphics). Times and memory figures are estimates until Phase 0 measures them.

### Content Studio

| | |
|---|---|
| What it does | The web interface: brand profiles, campaign briefs, live job progress, previews, edit, regenerate, approve, reject, download, asset library search. |
| Why it is needed | One place for non-technical users to drive the whole system and make every approval decision. |
| Input | User actions; job events from the API Server over SSE. |
| Output | REST requests to the API Server. |
| Talks to | API Server only. |
| Runs | Locally, as a Next.js production server, viewed in the user's browser. |
| Hardware | About 0.2–0.5 GB RAM for the server; negligible CPU. |
| Fallback | If the event stream drops, it reconnects and reloads job state. If the API Server is down, it shows a clear offline message. |
| Cost | Free (MIT). |

### API Server

| | |
|---|---|
| What it does | The FastAPI application. Validates briefs and uploads, stores campaigns and brand profiles (Campaign Service, Brand Profile Service), creates jobs, streams events, serves files, records review decisions. |
| Why it is needed | A single, validated entry point keeps the database consistent and the Studio simple. |
| Input | HTTP requests and uploads. |
| Output | Database rows, stored files, HTTP responses, SSE events. |
| Talks to | Content Studio, Orchestrator, SQLite, File Store. |
| Runs | Locally (Uvicorn on port 8000). |
| Hardware | About 0.1–0.2 GB RAM; light CPU. |
| Fallback | Stateless apart from the database: a restart loses nothing. Idempotency keys make retried requests safe. |
| Cost | Free (MIT). |

### Brand Context Builder

| | |
|---|---|
| What it does | Turns a full brand profile into small, purpose-built packs: an LLM pack (voice, audience, rules, 2–3 short approved examples), an image style pack (style keywords, negative prompts, palette hints), a render pack (logo files, colors, fonts, template) and QC rules. It stores a snapshot with the job. |
| Why it is needed | A 4B model with a modest context window does better with about 800 focused tokens than a whole brand book. Each engine needs a different slice. |
| Input | BRAND row, BRAND_ASSET files, recent approved deliverables. |
| Output | BrandContextPack (JSON) and `brand_snapshot` on the job. |
| Talks to | SQLite, File Store; used by the Job Worker before planning, rendering and QC. |
| Runs | Locally, as a module of the backend. |
| Hardware | Negligible. |
| Fallback | Missing optional fields are left out. A missing logo or font blocks image and reel deliverables with a clear message, before any generation is spent. |
| Cost | Free. |

### Orchestrator

| | |
|---|---|
| What it does | Turns a job into a task graph. Each requested deliverable becomes a branch: static image (A), reel (B) or text-only (C). Each task gets a type, a lane and dependencies. It re-plans a single branch when a user asks to regenerate. |
| Why it is needed | It keeps "what needs doing" separate from "doing it", so retries, partial regeneration and cancellation affect only the right tasks. |
| Input | Job, validated ContentPlan, deliverable list, brand data policy. |
| Output | TASK and TASK_DEPENDENCY rows. |
| Talks to | API Server (job creation), Job Worker (after planning), SQLite. |
| Runs | Locally, as a backend module. |
| Hardware | Negligible. |
| Fallback | If the plan is missing parts (for example no storyboard), only the affected branch is blocked and the others continue. |
| Cost | Free. |

### Job Queue

| | |
|---|---|
| What it does | Durable storage of tasks with status, attempts, lease expiry, lane and priority, in SQLite tables. |
| Why it is needed | Work survives crashes and restarts, and retries are counted. A separate broker such as Redis is not needed on one machine. |
| Input | New tasks from the Orchestrator; claims and updates from the Job Worker. |
| Output | The next claimable task; task history. |
| Talks to | Orchestrator, Job Worker, API Server (for status). |
| Runs | Locally, inside `app.db`. |
| Hardware | Negligible. |
| Fallback | An expired lease returns a task to the queue. A busy database is retried. |
| Cost | Free. Upgrade path: a PostgreSQL-backed queue. |

### Job Worker

| | |
|---|---|
| What it does | Claims tasks and runs the matching handler (plan, image, voice, compose, QC). It renews leases, enforces lanes and RAM limits, applies retry and fallback policy, honours cancellation and reports progress. |
| Why it is needed | All slow and failure-prone work happens here, away from the user interface. |
| Input | Tasks from the Job Queue; files from the File Store. |
| Output | Files, status updates, PROVIDER_CALL rows, events. |
| Talks to | Job Queue, Ollama, Image Provider Router, Piper TTS, Template Renderer, Image Processor, Subtitle Builder, Video Composer, QC Engine, File Store. |
| Runs | Locally, as its own Python process. |
| Hardware | Small itself; it decides how much of the machine the engines get. Lanes: `llm` 1 task, `cpu` 1 task, `net` up to 2, `light` up to 2. By default `llm` and `cpu` do not run together on 4 cores. |
| Fallback | Crash-safe through leases. Handlers are idempotent: rerunning a task overwrites its own outputs only. |
| Cost | Free. |

### Ollama (LLM engine)

| | |
|---|---|
| What it does | Runs Qwen3 4B (4-bit) and answers chat requests with JSON that matches a supplied schema. The worker's LLM client sends `think: false`, a modest temperature (about 0.4) and an 8k context. |
| Why it is needed | It writes concepts, hooks, captions, hashtags, scripts, image prompts and storyboards: the creative text that drives everything else. |
| Input | System prompt, BrandContextPack (LLM pack), brief, JSON schema. |
| Output | ContentPlan JSON (in two steps: concepts, then per-deliverable details). |
| Talks to | Job Worker only. |
| Runs | Locally (port 11434). |
| Hardware | About 2.5 GB download; 3–4 GB RAM while loaded; about 6–10 tokens per second on this CPU (estimate). The integrated GPU through Vulkan is an optional experiment. |
| Fallback | Retries with backoff while offline. Invalid JSON gets two repair attempts. After that comes a manual or template plan in the Studio. A hosted LLM is possible only if the brand allows it. Llama 3.2 3B is an English-only alternative model. |
| Cost | Free (Ollama MIT, Qwen3 Apache-2.0). |

### Image Provider Router

| | |
|---|---|
| What it does | Gives the worker one `generate_background(prompt, size, seed)` call. It picks a provider by brand data policy, remaining quota and health, and falls through the chain: Cloudflare Workers AI → Hugging Face Inference Providers → Local CPU Generator → template background. It logs every call and opens a circuit breaker after repeated failures. |
| Why it is needed | Free hosted tiers are limited and unreliable. One switching point keeps the rest of the pipeline provider-agnostic. |
| Input | Image prompt, negative prompt, target aspect, seed, data policy. |
| Output | Raw image file plus metadata (provider, model, seed, units used). |
| Talks to | Job Worker, hosted providers over HTTPS, Local CPU Generator, cache, PROVIDER_CALL. |
| Runs | Locally; the providers it calls may be hosted. |
| Hardware | Negligible itself. |
| Fallback | It is the fallback mechanism. The last step, a template background, cannot fail. |
| Cost | Free within provider allocations (Cloudflare: 10,000 neurons per day; Hugging Face: small monthly credit, at the time of writing). Paid providers are opt-in per brand. |

### Local CPU Generator (optional)

| | |
|---|---|
| What it does | Generates images offline with Stable Diffusion 1.5 plus an LCM speed-up, through ComfyUI in CPU mode or FastSD CPU, behind an HTTP API. |
| Why it is needed | AI imagery still works offline, or when hosted quota is gone, without paying. |
| Input | Prompt, seed, size (512–768 px). |
| Output | PNG. |
| Talks to | Image Provider Router. |
| Runs | Locally, only when enabled. |
| Hardware | 3–5 GB RAM; about 30–90 s per image (estimate). Requires Ollama to be unloaded first. |
| Fallback | Template background. |
| Cost | Free. ComfyUI is GPL-3.0 and runs as a separate program; SD 1.5 weights are under CreativeML OpenRAIL-M, which allows commercial use with use restrictions. |

### Template Renderer

| | |
|---|---|
| What it does | Fills an HTML/CSS template with the brand's logo, colors and fonts, the headline, body, call to action and background image. It renders the result to PNG in headless Microsoft Edge through Playwright. It also renders transparent subtitle cards and end cards for reels, and reports whether any text overflowed its box. |
| Why it is needed | Exact, brand-safe typography in Bangla and English. A browser shapes Bangla conjuncts correctly; Pillow on Windows needs extra libraries to do so. |
| Input | Render pack, template id, text fields, background image, target size. |
| Output | PNG files plus a layout report (overflow, final font sizes, logo position). |
| Talks to | Job Worker, File Store. |
| Runs | Locally (Edge is already installed on Windows 11). |
| Hardware | 0.3–0.6 GB RAM while open; 1–3 s per render. |
| Fallback | If text overflows, it steps the font size down, then switches to a shorter copy variant, then flags the deliverable for editing. |
| Cost | Free (Playwright Apache-2.0). Fonts must allow embedding; Noto Sans Bengali, Hind Siliguri and Anek Bangla are under the SIL Open Font License. |

### Image Processor (Pillow)

| | |
|---|---|
| What it does | Raster operations: decode and verify downloads, crop to aspect with a focus point, resize, light color and sharpness adjustment, optional background removal for product photos, export to PNG or JPEG in platform sizes. |
| Why it is needed | Provider outputs come in fixed sizes and quality. Platform formats need exact pixel sizes. |
| Input | Raw images, uploaded photos, crop presets. |
| Output | Processed PNG or JPEG files. |
| Talks to | Job Worker, File Store. |
| Runs | Locally. |
| Hardware | Light; under 1 s per image. |
| Fallback | A corrupt input fails the task as a permanent error, and the router is asked for a new image. |
| Cost | Free. |

### Voice Engine (Piper TTS)

| | |
|---|---|
| What it does | Turns each scene's voice line into a WAV file. The speaking rate (`length_scale`) is used for small timing adjustments. |
| Why it is needed | Voiceover for reels without paid services. |
| Input | Text, voice id, speaking rate. |
| Output | One WAV per scene, plus its measured duration. |
| Talks to | Job Worker, cache. |
| Runs | Locally, as a short-lived process. |
| Hardware | Light; faster than real time on CPU. |
| Fallback | Another voice or engine (see [reel-generation-workflow.md](../workflows/reel-generation-workflow.md)), then an uploaded human recording, then a reel with on-screen text and music only, flagged for review. |
| Cost | Free. The engine is GPL-3.0 (current fork); voices have individual licenses that must be checked. |

### Subtitle Builder (with optional faster-whisper)

| | |
|---|---|
| What it does | Splits each scene's line into short cues and times them from the measured voice audio. It writes an SRT file and asks the Template Renderer for one transparent PNG card per cue. If the voiceover was uploaded rather than synthesized, it uses faster-whisper to find the timings. |
| Why it is needed | Most short-form video is watched muted. Correct Bangla shaping in burned-in subtitles needs browser rendering. |
| Input | Scene text, WAV durations, timing plan. |
| Output | `subtitles.srt`, cue PNGs, cue list (start, end, file). |
| Talks to | Job Worker, Template Renderer. |
| Runs | Locally. |
| Hardware | Light. faster-whisper small model on CPU takes roughly 1 GB RAM and real-time-scale speed (estimate). |
| Fallback | If cards fail to render, the reel is built without burned-in subtitles and the SRT is delivered alongside it, flagged in review. |
| Cost | Free (faster-whisper MIT). |

### Music Library

| | |
|---|---|
| What it does | Stores licensed or royalty-free tracks with a license record each (source, license, attribution text, allowed platforms, proof). It picks a track by mood and length. |
| Why it is needed | Copyrighted music causes takedowns and muted videos. A license record per track makes the choice auditable. |
| Input | Mood tag from the plan, brand restrictions. |
| Output | Track file and license record; attribution text added to the caption when required. |
| Talks to | Job Worker, Video Composer. |
| Runs | Locally (files in `data/music/`). |
| Hardware | Negligible. |
| Fallback | A track without a license record is never used. If no track fits, the reel is made with voice only and flagged. |
| Cost | Depends on the sources the company chooses. Each source's license must be read and recorded; "royalty-free" does not always mean free for every platform or commercial use. |

### Video Composer (FFmpeg)

| | |
|---|---|
| What it does | Renders each scene clip with motion, then joins the scenes with crossfades. It overlays logo and subtitle cards, mixes voice and ducked music, normalizes loudness and encodes H.264 + AAC MP4 at 1080 × 1920, 30 fps. |
| Why it is needed | It is the only practical way to make reels on this hardware: motion graphics from stills, which a CPU can render in minutes. |
| Input | Scene images, timing plan, WAVs, music track, cue PNGs, logo, end card. |
| Output | Scene clips and the final MP4. |
| Talks to | Job Worker, File Store. |
| Runs | Locally, as child processes. |
| Hardware | The heaviest regular task: all 4 cores for 2–5 minutes per reel (estimate), 0.3–1 GB RAM. |
| Fallback | One retry, then simplified mode (static scenes, crossfades only), then fail with FFmpeg's error log attached. |
| Cost | Free. Use one tested Windows build and record its version and license (LGPL or GPL). |

### QC Engine

| | |
|---|---|
| What it does | Runs automated checks: file integrity, sizes, duration, frame rate, audio presence, logo presence, text overflow, platform text limits, banned words, palette, loudness, blank frames. It writes a QC report and decides between auto-regenerate, warn and pass. |
| Why it is needed | It catches broken output before a person spends time on it, and makes review faster. |
| Input | Deliverable files, QC rules from the BrandContextPack, layout reports, timing plan. |
| Output | `qc_report.json` with blocking failures and warnings. |
| Talks to | Job Worker, File Store; results are shown in the Studio. |
| Runs | Locally (ffprobe, FFmpeg analysis filters, Pillow). |
| Hardware | Light; seconds per deliverable. |
| Fallback | If a check itself crashes, the report marks it "not run" and the deliverable needs explicit human confirmation. |
| Cost | Free. |

### SQLite database

| | |
|---|---|
| What it does | Holds brands, campaigns, jobs, tasks, deliverables, assets, review events and provider calls. |
| Why it is needed | It is the single source of truth, and it is easy to back up as one file. |
| Input | Writes from the API Server and the Job Worker. |
| Output | Queries for status, previews and the queue. |
| Talks to | API Server, Orchestrator, Job Worker. |
| Runs | Locally (`data/app.db`, WAL mode). |
| Hardware | Negligible. |
| Fallback | A busy timeout handles lock contention. Daily backups are taken with SQLite's online backup to a second folder. |
| Cost | Free (public domain). Upgrade: PostgreSQL. |

### File Store and Asset Library

| | |
|---|---|
| What it does | Stores every file under a predictable path. The Asset Library is the approved subset, organized by brand and month, each with a `provenance.json` (prompts, providers, models and their licenses, music license, brand profile version, approver, date). |
| Why it is needed | Previews, downloads, caching, reproducibility and rights audits. |
| Input | Files from the API Server and the Job Worker. |
| Output | Files for previews, later tasks and downloads. |
| Talks to | API Server, Job Worker. |
| Runs | Locally (`data/`). |
| Hardware | About 10–30 MB per reel and 1–3 MB per image including intermediates. Cleanup keeps job folders small. |
| Fallback | Atomic writes (temporary name, then rename). A free-space check before heavy tasks. |
| Cost | Free. |

### Hosted image providers (optional)

| | |
|---|---|
| What they do | Generate AI backgrounds with larger models than this laptop can run. First choice: Cloudflare Workers AI with FLUX.1 [schnell]. Second: Hugging Face Inference Providers. Paid providers only when opted in. |
| Why they are needed | Much better and faster images than local CPU generation, at no cost within their limits. |
| Input | Text prompt only (subject to the brand's data policy). |
| Output | Image bytes. |
| Talks to | Image Provider Router only. |
| Runs | Hosted (data leaves the machine). |
| Hardware | None locally. |
| Fallback | The rest of the provider chain. |
| Cost | Cloudflare: free up to 10,000 neurons per day, then $0.011 per 1,000 neurons on paid plans. Hugging Face: $0.10 monthly credit for free users, $2 for PRO (at the time of writing). Each provider's terms on output ownership and acceptable use must be read before commercial use. |

## Key data contracts

| Object | Produced by | Consumed by | Main fields |
|---|---|---|---|
| CampaignBrief | Content Studio | API Server, Brand Context Builder, Ollama | company, brand, product, objective, audience, platforms, language, content types, tone, message, call to action, locked text, deliverables |
| BrandContextPack | Brand Context Builder | Ollama, Image Provider Router, Template Renderer, QC Engine | `llm`, `image_style`, `render`, `qc` sections |
| ContentPlan | Ollama, validated by the Job Worker | Orchestrator and all pipelines | concepts, hooks, per-deliverable copy, hashtags, image prompts, storyboard |
| Task | Orchestrator | Job Worker | type, lane, input, dependencies, attempts, lease, status |
| QCReport | QC Engine | Studio, Job Worker | checks with result (pass, warn, fail, not run), details, blocking flag |
| Provenance | API Server on approval | Asset Library, audits | prompts, providers, models, licenses, seeds, brand version, approver |

The ContentPlan schema is shown in [complete-content-workflow.md](../workflows/complete-content-workflow.md).

## Inputs and outputs

The whole system takes a brief and brand assets in and puts approved files with provenance out. The table under "Key data contracts" lists what passes between components.

## Component responsibilities

Each component above has one job. Two boundaries matter most. Only the Job Worker calls engines. Only templates, never AI models, place brand-critical elements.

## Error and fallback handling

Each component's own fallback is listed in its table. The cross-cutting machinery is described in [error-handling-workflow.md](../workflows/error-handling-workflow.md): leases, retries, circuit breakers, idempotency and cancellation.
