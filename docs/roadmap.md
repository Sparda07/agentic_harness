# Implementation roadmap

> AI Content Generation Harness · architecture blueprint · draft 0.1 · reviewed 22 December 2026

## Purpose

This document gives the recommended order for building the harness. Each phase ends with something that works on its own. The riskiest assumptions are tested first, before code depends on them.

## Phases

```mermaid
flowchart LR
    %% Recommended implementation order. Explained in docs/roadmap.md
    p0["Phase 0<br/>Spikes on this laptop<br/>speed · Bangla · licenses"]
    p1["Phase 1<br/>Foundations<br/>API · DB · queue · worker<br/>tool registry · guardrail hooks"]
    p2["Phase 2<br/>Brands + text pipeline<br/>model gateway · context manager<br/>planning · captions · review list"]
    p3["Phase 3<br/>Image pipeline<br/>templates first, then AI"]
    p4["Phase 4<br/>Reel pipeline<br/>voice · timing · FFmpeg"]
    p5["Phase 5<br/>Review + Library + Console<br/>edit · regenerate · download<br/>management screens"]
    p6["Phase 6<br/>Hardening + upgrades<br/>quotas · backups · Postgres"]

    p0 --> p1
    p1 --> p2
    p2 --> p3
    p3 --> p4
    p4 --> p5
    p5 --> p6

    classDef be fill:#EDE7F6,stroke:#5E35B1,color:#311B92
    classDef proc fill:#E0F7FA,stroke:#00838F,color:#004D40
    classDef human fill:#FCE4EC,stroke:#AD1457,color:#880E4F

    class p0 human
    class p1,p2,p6 be
    class p3,p4,p5 proc
```

### Phase 0 · Spikes on the real laptop

Short experiments, each with a pass criterion. Their results replace the estimates in [system-overview.md](architecture/system-overview.md).

| Spike | What to measure | Pass criterion |
|---|---|---|
| Ollama + Qwen3 4B | Tokens per second on CPU; JSON-schema success rate over 20 sample briefs (English and Bangla); Bangla quality judged by a fluent reader; optionally the Vulkan backend on the integrated GPU | At least 90% valid plans after repair; Bangla copy usable with light edits |
| Context budget | Prompt-processing speed (tokens per second); tokens for the same brief in English and Bangla with the Qwen3 tokenizer; whether Ollama reuses a repeated prompt start | Per-language budgets set so that a full plan stays within the 3–5 minutes estimated in the system overview |
| Template Renderer | Playwright + installed Edge rendering a Bangla headline with conjuncts at 1080 × 1350 | Correct shaping; under 3 s per render |
| Piper voices | Official model card license for the `bn_BD` voice; listening test; characters per second; English voice too | License allows commercial use; quality acceptable to the team |
| FFmpeg reel prototype | 4 stills → 20.0 s with crossfades, PNG subtitle cards, ducked music, loudness normalization; render time; Quick Sync encoder; libass with Bangla (for comparison) | Exact 20.0 s output; under 5 minutes per reel |
| Cloudflare Workers AI | 10 FLUX.1 schnell images; neurons used against the estimate; terms on use of outputs | Usage within about 20% of the estimate; terms allow commercial use |
| Local CPU Generator (optional) | ComfyUI CPU mode or FastSD CPU, SD 1.5 + LCM, seconds per image and RAM | Under 90 s per image with Ollama unloaded |
| License review | Voices, music sources, fonts, models, FFmpeg build | Written record for each item |

### Phase 1 · Foundations

Repository layout, SQLite schema and migrations, FastAPI skeleton (brands, campaigns, jobs), File Store with atomic writes. Job queue with leases, a worker loop with lanes and RAM checks, SSE events, health endpoint, one start script for all processes. The **Tool Registry** with recipes and `config/tools.yaml`; the **Guardrail Engine** framework with its checkpoint hooks and GUARDRAIL_EVENT; traces in PROVIDER_CALL; the SETTING table. See [agent-core.md](architecture/agent-core.md).

Exit: a dummy task graph runs end to end, survives killing the worker mid-task, and can be cancelled. A disabled or unregistered tool cannot run, and every task leaves a trace.

### Phase 2 · Brand profiles and the text pipeline

Brand profile screens and asset upload, Brand Context Builder, the **Model Gateway** for Ollama (roles, pinned digests, timing), the **Context Manager** (prompt templates with versions, token budget, saved prompts), the ContentPlan schema with input and plan guardrails (including "no new facts" and the claims policy) and repair prompts, the fallback plan form. The first evaluation set of 10 briefs, run from the command line. Text-only deliverables, and a minimal review list to approve or reject captions.

Exit: 10 real briefs produce valid plans; captions are reviewed and approved in the Studio.

### Phase 3 · Image pipeline, templates first

Template Renderer with three starter templates per format, Image Processor, platform size presets. The Image Provider Router is built in this order: **template-only first**, then Cloudflare Workers AI, then Hugging Face, then the optional local generator. Image QC.

Exit: English and Bangla posts from template-only and from Cloudflare. Fallback shown by disconnecting the network mid-job.

### Phase 4 · Reel pipeline

Piper integration with per-sentence synthesis, the timing planner (unit-tested against the worked example in [reel-generation-workflow.md](workflows/reel-generation-workflow.md)), subtitle cards, the Music Library with license records, the two-pass FFmpeg composer, reel QC.

Exit: 10 reels, all exactly 20.0 s and 1080 × 1920. The no-voice fallback and simplified render mode both demonstrated.

### Phase 5 · Review, editing, the Asset Library and the Management Console

Previews in phone frames, text edits that re-render only what changed, partial regeneration (background, copy, voice, music), approve and reject with notes, ZIP download per campaign, Asset Library with provenance. The **Management Console**: jobs and queue, tools, models, guardrail rules and feedback notes ("remember this"), usage and cost, job traces, prompt versions, system and settings history.

Exit: a full campaign (posts, reel, captions) goes from brief to approved download without leaving the Studio.

### Phase 6 · Hardening, then upgrades

Duplicate-brief fingerprint check, circuit breakers, cleanup jobs, daily database backups, performance tuning (for example Quick Sync). Then the optional upgrades, in order of value:

- A remote GPU adapter (ComfyUI on rented hardware)
- Paid providers per brand
- PostgreSQL with a PostgreSQL-backed queue
- User accounts with Admin, Creator and Reviewer roles
- Example retrieval by embeddings, once brands have hundreds of approved examples
- Evaluation runs from the Management Console

## Testing approach

| Level | What |
|---|---|
| Unit | Timing planner, plan validation and guardrail rules, context trimming, provider router decisions (with fake providers), idempotency, lane scheduling |
| Golden files | Each template rendered with fixed text and compared with an approved image; Bangla samples included |
| Integration | One campaign end to end with fake AI providers, run on every change |
| Evaluation set | 10–20 sample briefs run before any model or prompt version change; valid-plan rate, guardrail blocks and time compared with the last run |
| Manual | Weekly review of real output quality with the content team |

## Inputs and outputs

| Input | Output |
|---|---|
| This blueprint, Phase 0 measurements | A working harness, delivered in six usable increments |

## Component responsibilities

| Phase | Components built |
|---|---|
| 1 | API Server, Job Queue, Job Worker, File Store, SQLite, Content Studio shell, Tool Registry, Guardrail Engine framework |
| 2 | Brand Profile Service, Brand Context Builder, Orchestrator, Model Gateway, Context Manager, input and plan guardrails, text QC |
| 3 | Template Renderer, Image Processor, Image Provider Router, image QC |
| 4 | Voice Engine, Subtitle Builder, Music Library, Video Composer, reel QC |
| 5 | Review screens, Asset Library, provenance, Management Console |
| 6 | Reliability features and upgrades |

## Error and fallback handling

The fallback paths are built in the same phase as the feature they protect, not left for later. Template-only images come before AI images, and the no-voice reel before the voice reel. The system therefore works end to end at every phase, even with every AI service switched off.
