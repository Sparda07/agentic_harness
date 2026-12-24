# High-level architecture

> AI Content Generation Harness · architecture blueprint · draft 0.1 · reviewed 22 December 2026

## Purpose

This document shows the building blocks of the harness and where each one runs. It covers which data moves between them, how the data is stored, and where data leaves the machine. Developers use it to see the system's shape before reading the component details. Stakeholders use it to see what runs locally and what does not.

## Architecture at a glance

```mermaid
flowchart LR
    %% High-level system architecture. Explained in docs/architecture/high-level-architecture.md
    user(["Content team"])

    subgraph FE["Frontend · runs locally"]
        studio["Content Studio<br/>Next.js · TypeScript · Tailwind"]
        mgmt["Management Console<br/>part of the Studio"]
    end

    subgraph BE["Backend · runs locally · Python"]
        api["API Server<br/>FastAPI"]
        orch["Orchestrator"]
        worker["Job Worker"]
        router["Image Provider Router"]
    end

    subgraph CORE["Agent core · backend modules"]
        reg["Tool Registry"]
        guard["Guardrail Engine"]
        ctx["Context Manager"]
        gw["Model Gateway"]
    end

    subgraph AIL["Local AI engines"]
        ollama["Ollama<br/>Qwen3 4B"]
        piper["Voice Engine<br/>Piper TTS"]
        whisper["faster-whisper<br/>optional"]
        localgen["Local CPU Generator<br/>optional · slow"]
    end

    subgraph PROC["Local processing"]
        render["Template Renderer<br/>HTML to PNG"]
        pillow["Image Processor<br/>Pillow"]
        subs["Subtitle Builder"]
        ffmpeg["Video Composer<br/>FFmpeg"]
        qc["QC Engine"]
    end

    subgraph CLOUD["Hosted services · optional · data leaves the machine"]
        cf["Cloudflare Workers AI<br/>free daily allocation"]
        hf["Hugging Face<br/>Inference Providers"]
        paid["Paid providers<br/>opt-in upgrade"]
    end

    subgraph ST["Local storage"]
        db[("SQLite<br/>app data · job queue · traces")]
        files[("File Store<br/>brands · uploads · jobs · library")]
    end

    user --> studio
    studio -- "REST + SSE" --> api
    mgmt -- "settings, usage, traces" --> api
    api -- "create job" --> orch
    orch -- "recipes" --> reg
    orch -- "task graph" --> db
    api -- "campaigns, brands, reviews, settings" --> db
    api -- "previews, downloads" --> files
    worker -- "claim tasks, report status" --> db
    worker -- "run tool" --> reg
    worker -- "check before and after" --> guard
    worker -- "LLM prompts" --> ctx
    ctx --> gw
    gw -- "text, voice" --> AIL
    reg -- "image tools" --> router
    router -. "fallback" .-> localgen
    router -. "HTTPS" .-> CLOUD
    reg -- "render, compose, check" --> PROC
    PROC -- "PNG, WAV, MP4, reports" --> files

    classDef fe fill:#E3F2FD,stroke:#1565C0,color:#0D47A1
    classDef be fill:#EDE7F6,stroke:#5E35B1,color:#311B92
    classDef ailocal fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20
    classDef proc fill:#E0F7FA,stroke:#00838F,color:#004D40
    classDef store fill:#ECEFF1,stroke:#455A64,color:#263238
    classDef hosted fill:#FFF3E0,stroke:#E65100,color:#BF360C,stroke-dasharray:5 5
    classDef human fill:#FCE4EC,stroke:#AD1457,color:#880E4F

    class user human
    class studio,mgmt fe
    class api,orch,worker,router,reg,guard,ctx,gw be
    class ollama,piper,whisper,localgen ailocal
    class render,pillow,subs,ffmpeg,qc proc
    class cf,hf,paid hosted
    class db,files store
    style FE fill:#F5FAFF,stroke:#1565C0
    style BE fill:#FAF8FF,stroke:#5E35B1
    style CORE fill:#F6F2FF,stroke:#5E35B1,stroke-width:2px
    style AIL fill:#F5FBF5,stroke:#2E7D32
    style PROC fill:#F3FCFD,stroke:#00838F
    style ST fill:#F7F9FA,stroke:#455A64
    style CLOUD fill:#FFFBF5,stroke:#E65100,stroke-dasharray:6 4
```

Colours are used the same way in every diagram: blue for the frontend, purple for backend logic, green for local AI engines, teal for local processing, grey for storage. Orange dashed boxes mark hosted services that are optional and only used when allowed.

| Layer | Runs | What lives there |
|---|---|---|
| Frontend | Local, in the browser | **Content Studio**: the only screen people use. Campaign briefs, brand profiles, live progress, previews, editing, approval, downloads. Its **Management Console** area shows jobs, tools, models, guardrail rules, usage and traces, and holds the settings. |
| Backend | Local Python processes | **API Server** (FastAPI) handles requests and never does slow work itself. The **Orchestrator** turns a brief into a task graph. The **Job Worker** runs tasks one lane at a time. The **Image Provider Router** picks an image source. |
| Agent core | Modules inside the backend processes | **Tool Registry** (the only list of allowed actions), **Model Gateway** (every model call), **Context Manager** (every prompt, within a token budget) and **Guardrail Engine** (checks before and after every step). See [agent-core.md](agent-core.md). |
| Local AI engines | Local processes on CPU | **Ollama** with Qwen3 4B for text, **Piper TTS** for voice, and optionally **faster-whisper** and a **Local CPU Generator** for images |
| Local processing | Local programs | **Template Renderer** (HTML to PNG in headless Edge), **Image Processor** (Pillow), **Subtitle Builder**, **Video Composer** (FFmpeg), **QC Engine** |
| Hosted services | Internet, optional | **Cloudflare Workers AI** and **Hugging Face Inference Providers** for AI images within their free limits; paid providers only if a brand opts in |
| Storage | Local disk | **SQLite** for records and the job queue; **File Store** for all files; **Asset Library** for approved work |

## Runtime topology

Everything runs on the one laptop as five separate processes. They talk over localhost HTTP or through the database.

| Process | Port | Started by | Notes |
|---|---|---|---|
| Content Studio (Next.js production server) | 3000 | Start script | Talks only to the API Server |
| API Server (FastAPI via Uvicorn) | 8000 | Start script | Writes to SQLite; serves previews and downloads from the File Store |
| Job Worker (Python) | — | Start script | Polls SQLite for tasks; calls engines and programs |
| Ollama | 11434 | Windows service or start script | Loads Qwen3 4B on first request; unloads on request or after idle time |
| Local CPU Generator, optional (ComfyUI or FastSD CPU) | 8188 for ComfyUI | Start script, only if enabled | Never runs while Ollama has a model loaded |

The agent-core modules (Tool Registry, Model Gateway, Context Manager, Guardrail Engine) are libraries inside the API Server and Job Worker, not extra processes.

FFmpeg, Piper and headless Edge are not servers. The Job Worker starts them as short-lived child processes for each task and stops them on cancel.

The worker is a separate process on purpose. If a render crashes or the worker is restarted, the API and the Studio keep working. Unfinished tasks are picked up again when their lease runs out.

## Where data leaves the machine

The default is that nothing does. Each brand profile has a **data policy** that the Image Provider Router and any hosted adapter must check:

| Policy | What may be sent out | Typical use |
|---|---|---|
| `local_only` | Nothing | Confidential launches; offline work |
| `hosted_images` (default for new brands, can be changed) | Image prompts only: short English scene descriptions without brand names, prices or client data | Normal daily work |
| `hosted_all` | Image prompts, voiceover text, and, if a hosted LLM is configured, the brief and brand voice | Only with the client's agreement |

Product photos, logos, uploaded files and finished assets are never sent to a hosted generator. They are combined with AI backgrounds locally.

## Data flow

```mermaid
flowchart TB
    %% Data flow between frontend, backend, AI engines, database and storage. Explained in docs/architecture/high-level-architecture.md
    subgraph FE["Frontend"]
        studio["Content Studio"]
    end

    subgraph BE["Backend"]
        api["API Server"]
        worker["Job Worker"]
    end

    subgraph AI["AI engines"]
        llm["Ollama · Qwen3 4B<br/>local"]
        imgp["Image Provider Router<br/>local or hosted"]
        tts["Piper TTS<br/>local"]
    end

    subgraph MEDIA["Processing"]
        media["Template Renderer · Pillow<br/>Subtitle Builder · FFmpeg · QC"]
    end

    subgraph ST["Storage"]
        db[("SQLite")]
        files[("File Store")]
    end

    studio -- "brief, uploads, edits, approvals" --> api
    api -- "progress and previews over SSE" --> studio
    api -- "campaign, job, task and review rows" --> db
    api <-- "uploads in, previews and downloads out" --> files
    worker <-- "claim tasks, write status and QC results" --> db
    worker <-- "prompt + BrandContextPack, ContentPlan JSON back" --> llm
    worker <-- "image prompt, raw image back" --> imgp
    worker <-- "voice line, WAV back" --> tts
    worker -- "plan + raw assets" --> media
    media -- "PNG, SRT, MP4, QC report" --> files

    classDef fe fill:#E3F2FD,stroke:#1565C0,color:#0D47A1
    classDef be fill:#EDE7F6,stroke:#5E35B1,color:#311B92
    classDef ailocal fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20
    classDef proc fill:#E0F7FA,stroke:#00838F,color:#004D40
    classDef store fill:#ECEFF1,stroke:#455A64,color:#263238

    class studio fe
    class api,worker be
    class llm,imgp,tts ailocal
    class media proc
    class db,files store
    style FE fill:#F5FAFF,stroke:#1565C0
    style BE fill:#FAF8FF,stroke:#5E35B1
    style AI fill:#F5FBF5,stroke:#2E7D32
    style MEDIA fill:#F3FCFD,stroke:#00838F
    style ST fill:#F7F9FA,stroke:#455A64
```

1. The Studio sends the **CampaignBrief** (JSON) and any uploads to the API Server.
2. The API Server stores the campaign, creates a **job** and its first task in SQLite, saves uploads in the File Store, and returns at once with a job id.
3. The Job Worker claims the planning task. It reads the brief and the brand snapshot, then sends a prompt plus the **BrandContextPack** to Ollama.
4. Ollama returns a **ContentPlan** as JSON that must match a schema. The worker validates it and creates the next tasks.
5. The worker sends image prompts to the Image Provider Router, which returns raw images from whichever provider answered.
6. The worker sends voice lines to Piper TTS and gets back one WAV file per scene.
7. The processing programs combine plan, raw images, audio and brand files into PNGs, subtitle files, MP4s and a QC report, all written to the File Store.
8. The worker records status, QC results and file paths in SQLite. The API Server streams progress to the Studio over Server-Sent Events (SSE).
9. When a person approves a deliverable, the API Server copies its files into the Asset Library with a provenance record.

## Data model

```mermaid
erDiagram
    %% Initial SQLite data model. Explained in docs/architecture/high-level-architecture.md
    BRAND ||--o{ BRAND_ASSET : owns
    BRAND ||--o{ CAMPAIGN : runs
    CAMPAIGN ||--o{ JOB : triggers
    JOB ||--o{ TASK : contains
    TASK ||--o{ TASK_DEPENDENCY : "waits on"
    JOB ||--o{ DELIVERABLE : produces
    DELIVERABLE ||--o{ ASSET : "made of"
    DELIVERABLE ||--o{ REVIEW_EVENT : records
    TASK ||--o{ PROVIDER_CALL : logs
    JOB ||--o{ GUARDRAIL_EVENT : "checked by"
    BRAND ||--o{ FEEDBACK_NOTE : remembers
    REVIEW_EVENT ||--o| FEEDBACK_NOTE : "may become"

    BRAND {
        string id PK
        string company_name
        string brand_name
        int profile_version
        json voice
        json visual
        json rules
    }
    BRAND_ASSET {
        string id PK
        string brand_id FK
        string kind "logo, font, product_photo, music, template"
        string path
        string license_note
    }
    CAMPAIGN {
        string id PK
        string brand_id FK
        json brief
        string language
        string platform
    }
    JOB {
        string id PK
        string campaign_id FK
        string idempotency_key UK
        json brand_snapshot
        string status
        bool cancel_requested
    }
    TASK {
        string id PK
        string job_id FK
        string type
        string lane
        string status
        int attempts
        datetime lease_until
        json input
        json output
        string error
    }
    TASK_DEPENDENCY {
        string task_id FK
        string depends_on_id FK
    }
    DELIVERABLE {
        string id PK
        string job_id FK
        string kind "image, reel, text"
        string status
        json qc_report
    }
    ASSET {
        string id PK
        string deliverable_id FK
        string path
        string mime
        int width
        int height
        float duration_s
        string sha256
    }
    REVIEW_EVENT {
        string id PK
        string deliverable_id FK
        string action
        string note
        datetime at
    }
    PROVIDER_CALL {
        string id PK
        string task_id FK
        string provider
        string model_version
        string prompt_version
        int tokens_in
        int tokens_out
        string prompt_ref
        string outcome
        int latency_ms
        float units_used
    }
    GUARDRAIL_EVENT {
        string id PK
        string job_id FK
        string task_id FK
        string deliverable_id FK
        string checkpoint "input, plan, tool, output, human"
        string rule
        string result "block, repair, warn, override"
        json evidence
        string override_reason
        datetime at
    }
    FEEDBACK_NOTE {
        string id PK
        string brand_id FK
        string review_event_id FK
        string language
        string platform
        string kind "rule, example"
        string text
        bool active
    }
    SETTING {
        string key PK
        json value
        json previous
        string changed_by
        datetime changed_at
    }
```

| Table | Holds | Notes |
|---|---|---|
| BRAND | One row per brand, with profile version, voice, visual rules and do/don't rules | Editing a profile increments `profile_version`; old versions stay readable |
| BRAND_ASSET | Logos, fonts, product photos, music and templates | `license_note` is required for music and stock images |
| CAMPAIGN | The brief as entered | |
| JOB | One run for one campaign | `idempotency_key` is unique, so a double submit cannot create two jobs. `brand_snapshot` freezes the profile used. |
| TASK | One unit of work, with type, lane, status, attempts and lease | See [error-handling-workflow.md](../workflows/error-handling-workflow.md) |
| TASK_DEPENDENCY | Which tasks must finish before another starts | |
| DELIVERABLE | One requested output (post, reel, caption set), with status and QC report | See the review states in [complete-content-workflow.md](../workflows/complete-content-workflow.md) |
| ASSET | Files that make up a deliverable, with size, duration and hash | The hash detects corruption and duplicates |
| REVIEW_EVENT | Approve, reject and edit actions with notes | Audit trail |
| PROVIDER_CALL | Each call to an AI model or provider, local or hosted: model version, prompt template version, tokens, outcome, latency, units used | Feeds quota tracking, circuit breakers and job traces |
| GUARDRAIL_EVENT | Every guardrail result other than pass: checkpoint, rule, result, evidence, override reason | See [agent-core.md](agent-core.md) |
| FEEDBACK_NOTE | Reviewer notes a brand's future prompts should follow | Created only when a reviewer ticks "remember this" |
| SETTING | Management Console overrides of the configuration files, with old value, who and when | Audit trail for settings |

SQLite runs in WAL mode, with a busy timeout and short transactions. The API Server and the Job Worker can then both write without "database is locked" errors. Moving to PostgreSQL later changes the connection and the queue query, not the model.

## File Store layout

```text
data/
  app.db                              SQLite database
  brands/{brand_id}/
    logo/  fonts/  products/  templates/
  music/
    {track_id}.mp3                    audio file
    {track_id}.json                   license record: source, license, attribution, proof
  jobs/{job_id}/
    plan.json                         validated ContentPlan
    tasks/{task_id}/                  intermediate files per task
    tmp/                              scratch files, deleted on success or cancel
    deliverables/{deliverable_id}/    final files + qc_report.json
  library/{brand_id}/{yyyy-mm}/{deliverable_id}/
    final files + provenance.json     approved work only
  cache/
    images/{hash}.png                 reused when the same prompt, model and seed repeat
    tts/{hash}.wav                    reused when the same text and voice repeat
```

Files are written to a temporary name and renamed when complete, so a crash never leaves a half-written file under a final name. Job folders older than a set age (for example 14 days) are cleaned up. The library is kept.

## API surface (MVP)

| Method and path | Purpose |
|---|---|
| `GET /brands`, `POST /brands`, `GET /brands/{id}`, `PUT /brands/{id}` | Brand profiles |
| `POST /brands/{id}/assets` | Upload logos, fonts, product photos, templates |
| `POST /campaigns`, `GET /campaigns/{id}` | Campaign briefs |
| `POST /campaigns/{id}/jobs` | Start generation. Requires an `Idempotency-Key` header; returns 202 with `job_id` |
| `GET /jobs/{id}`, `GET /jobs/{id}/events` | Job status; live events over SSE |
| `POST /jobs/{id}/cancel` | Cancel a job |
| `GET /deliverables/{id}`, `PATCH /deliverables/{id}` | Read a deliverable; edit its text fields |
| `POST /deliverables/{id}/regenerate` | Regenerate all or part: background, copy, voice, music |
| `POST /deliverables/{id}/approve`, `POST /deliverables/{id}/reject` | Review decision |
| `GET /assets/{id}/file` | Preview or download a file |
| `GET /library` | Search approved assets by brand, platform, type and date |
| `GET /system/health`, `GET /system/usage` | Engine status, RAM, disk and provider quota usage |
| `GET /system/tools`, `PATCH /system/tools/{name}` | Tool Registry: list tools, adapters and health; enable, disable, reorder adapters, set limits |
| `GET /system/models`, `PATCH /system/models/{role}` | Models per role, versions and measured speed; choose the model for a role |
| `GET /system/guardrails`, `PUT /system/guardrails` | Global guardrail rules (per-brand rules are part of the brand profile) |
| `GET /jobs/{id}/trace` | Every task's tool, adapter, model, prompt version, tokens, time and guardrail events |
| `GET /system/settings/history` | Who changed which setting, when, and from what |

## Inputs and outputs

| Component | Receives | Produces |
|---|---|---|
| Content Studio | User actions | API requests |
| API Server | Requests, uploads | Database rows, files, SSE events |
| Orchestrator | A job and its validated plan | A task graph with lanes and dependencies |
| Job Worker | Claimed tasks | Engine calls, files, status updates |
| Engines and programs | Prompts, text, images, audio | Plans, images, WAV, PNG, MP4, reports |
| Storage | Writes from the API and the worker | Reads for previews, downloads and later tasks |

## Component responsibilities

- **Content Studio** shows state and collects decisions. It never calls engines directly.
- **API Server** validates and records, then returns quickly. It never waits on a model.
- **Orchestrator** decides what work a job needs and in which order, using only tools from the **Tool Registry**.
- **Agent core** modules decide what may run (Tool Registry), which model answers (Model Gateway), what the model is told (Context Manager) and whether a step may proceed (Guardrail Engine).
- **Job Worker** does the work, one lane at a time, within RAM limits, and reports progress.
- **Engines** (Ollama, Piper, image providers) are stateless. They receive everything they need in each call.
- **Processing programs** are deterministic. The same inputs give the same outputs, which makes caching and debugging possible.
- **Storage** is the single source of truth. A task can always be resumed from what is in SQLite and the File Store.

## Error and fallback handling

- If the **Job Worker** dies, its tasks' leases expire and they return to the queue; nothing is lost.
- If **Ollama** or a **provider** is down, tasks wait, retry or fall back (see [error-handling-workflow.md](../workflows/error-handling-workflow.md)).
- If **SQLite is busy**, writes wait up to the busy timeout and then retry.
- If the **disk is nearly full**, the worker pauses heavy tasks and the Studio shows why.
- If the **API Server** restarts, the Studio reconnects to the SSE stream and catches up from the job's stored events.
