# AI Content Generation Harness: architecture blueprint

> Draft 0.1 · reviewed 22 December 2026

## Purpose

This folder is the design for a local AI content harness. It turns a campaign brief into social images, posters, 20-second vertical reels, captions and hashtags, in English and Bangla, for several brands. It is designed for one Windows laptop with an Intel integrated GPU and 16 GB RAM, with no mandatory paid services. No application code exists yet. These documents come first.

## The whole system in one picture

```mermaid
flowchart TD
    %% Complete end-to-end content workflow, stages 1 to 8. Explained in docs/workflows/complete-content-workflow.md
    s1["1 · Campaign brief<br/>entered in Content Studio"]
    s2["2 · Brand profile loaded<br/>BrandContextPack built"]
    s3["3 · AI content planning<br/>Ollama returns ContentPlan JSON"]
    v3{"Plan valid?<br/>schema + brand rules"}
    fix["Repair prompt<br/>max 2 attempts"]
    tpl["Fallback plan<br/>template copy + manual edit"]
    s4["4 · Orchestrator<br/>one task graph per deliverable"]
    a["A · Static image pipeline"]
    b["B · 20-second reel pipeline"]
    c["C · Text-only pipeline<br/>captions · hashtags · scripts"]
    s7["7 · Quality control<br/>automated checks"]
    qcok{"Blocking checks<br/>pass?"}
    regen["Auto-regenerate<br/>failed part, max 2"]
    s8["8 · Review in Content Studio<br/>preview · edit · regenerate"]
    hum{"Human decision"}
    edit["Apply edit<br/>re-render affected parts"]
    lib[("Asset Library<br/>approved, downloadable")]
    rej["Rejected<br/>kept for history"]

    s1 --> s2 --> s3 --> v3
    v3 -- "no" --> fix
    fix -- "retry" --> s3
    fix -- "still invalid" --> tpl
    tpl --> s4
    v3 -- "yes" --> s4
    s4 --> a
    s4 --> b
    s4 --> c
    a --> s7
    b --> s7
    c --> s7
    s7 --> qcok
    qcok -- "no" --> regen
    regen --> s4
    qcok -- "yes, or attempts used up" --> s8
    s8 --> hum
    hum -- "approve" --> lib
    hum -- "edit" --> edit
    edit --> s7
    hum -- "regenerate" --> regen
    hum -- "reject" --> rej

    classDef fe fill:#E3F2FD,stroke:#1565C0,color:#0D47A1
    classDef be fill:#EDE7F6,stroke:#5E35B1,color:#311B92
    classDef ailocal fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20
    classDef proc fill:#E0F7FA,stroke:#00838F,color:#004D40
    classDef store fill:#ECEFF1,stroke:#455A64,color:#263238
    classDef human fill:#FCE4EC,stroke:#AD1457,color:#880E4F
    classDef fail fill:#FFEBEE,stroke:#C62828,color:#B71C1C

    class s1,s8 fe
    class s2,s4 be
    class s3 ailocal
    class a,b,c,s7,edit proc
    class lib store
    class hum human
    class fix,tpl,regen,rej fail
```

## Reading order

| Document | Read it to learn | Best for |
|---|---|---|
| [architecture/system-overview.md](architecture/system-overview.md) | What the system does, what this hardware can and cannot do, local versus free hosted versus paid, technology and license review, capacity, risks | Everyone |
| [architecture/high-level-architecture.md](architecture/high-level-architecture.md) | Building blocks, processes, data flow, data model, file layout, API | Developers, technical leads |
| [architecture/component-interaction.md](architecture/component-interaction.md) | One campaign call by call; every component's inputs, outputs, hardware, fallback and cost | Developers |
| [architecture/agent-core.md](architecture/agent-core.md) | The agent core: Tool Registry, models and the Model Gateway, context management, guardrails, the management system | Developers, technical leads, admins |
| [workflows/complete-content-workflow.md](workflows/complete-content-workflow.md) | Stages 1–8, brand context, the content plan, routing, review and export | Everyone |
| [workflows/image-generation-workflow.md](workflows/image-generation-workflow.md) | Static images: sources, provider chain, typography, sizes, checks | Developers, designers |
| [workflows/reel-generation-workflow.md](workflows/reel-generation-workflow.md) | 20-second reels: storyboard, timing, voice, subtitles, music, FFmpeg, validation | Developers, video editors |
| [workflows/quality-control-workflow.md](workflows/quality-control-workflow.md) | Automated checks and what always needs a human | Reviewers, developers |
| [workflows/error-handling-workflow.md](workflows/error-handling-workflow.md) | Task states, retries, fallbacks, cancellation, duplicates, failure scenarios | Developers |
| [roadmap.md](roadmap.md) | The recommended build order, starting with experiments on the real laptop | Project leads |

## Diagrams

Each diagram is stored once as a `.mmd` file in [diagrams/](diagrams/) and embedded unchanged in the documents.

| File | Type | Shows | Embedded in |
|---|---|---|---|
| `system-architecture.mmd` | Flowchart | Layers and components, local versus hosted | high-level-architecture |
| `data-flow.mmd` | Flowchart | What data moves between frontend, backend, engines and storage | high-level-architecture |
| `data-model.mmd` | Entity-relationship | SQLite tables | high-level-architecture |
| `processing-tiers.mmd` | Flowchart | Local, free hosted and paid tiers per capability | system-overview |
| `sequence-diagram.mmd` | Sequence | AI model and service interaction for one campaign | component-interaction |
| `agent-core.mmd` | Flowchart | How a task passes through the registry, guardrails, context and model gateway | agent-core |
| `context-assembly.mmd` | Flowchart | How one prompt is built within its token budget | agent-core |
| `guardrail-layers.mmd` | Flowchart | The five guardrail checkpoints and what happens on failure | agent-core |
| `end-to-end-workflow.mmd` | Flowchart | Stages 1–8 with branches A, B, C | complete-content-workflow, this page |
| `brand-context.mmd` | Flowchart | How brand context reaches each engine | complete-content-workflow |
| `task-graph.mmd` | Flowchart | Example task graph with lanes | complete-content-workflow |
| `review-state-diagram.mmd` | State | A deliverable from generation to approval | complete-content-workflow |
| `image-pipeline.mmd` | Flowchart | Static image pipeline with provider fallback | image-generation-workflow |
| `video-pipeline.mmd` | Flowchart | The 12-step reel pipeline | reel-generation-workflow |
| `reel-storyboard.mmd` | Gantt | The 20-second storyboard timeline | reel-generation-workflow |
| `quality-control.mmd` | Flowchart | Blocking, warning and human checks | quality-control-workflow |
| `job-state-diagram.mmd` | State | Background task lifecycle | error-handling-workflow |
| `job-worker-flow.mmd` | Flowchart | Worker loop, retries and fallbacks | error-handling-workflow |
| `implementation-phases.mmd` | Flowchart | Build order | roadmap |

### Colour key

| Colour | Meaning |
|---|---|
| Blue | Frontend (Content Studio) |
| Purple | Backend logic (API Server, Orchestrator, Job Worker, routing, agent core) |
| Green | Local AI engines (Ollama, Piper, local image generation) |
| Teal | Local processing (templates, Pillow, subtitles, FFmpeg, QC) |
| Grey | Storage (SQLite, File Store, Asset Library) |
| Orange, dashed border | Hosted services, optional; data leaves the machine |
| Pink | Human decisions |
| Red | Failure, retry and fallback paths |
| Amber | Automated warnings (quality control) |

### Viewing the diagrams

- GitHub and GitLab render the Mermaid blocks in these Markdown files directly.
- In VS Code, the built-in Markdown preview needs a Mermaid extension, such as "Markdown Preview Mermaid Support".
- Any `.mmd` file can be pasted into [mermaid.live](https://mermaid.live) to view or export it.

## Conventions

- **Component names** are the same in every document and diagram: Content Studio, API Server, Brand Context Builder, Orchestrator, Job Queue, Job Worker, Ollama (Qwen3 4B), Tool Registry, Model Gateway, Context Manager, Guardrail Engine, Management Console, Image Provider Router, Local CPU Generator, Template Renderer, Image Processor (Pillow), Voice Engine (Piper TTS), Subtitle Builder, Music Library, Video Composer (FFmpeg), QC Engine, SQLite, File Store, Asset Library.
- **"(estimate)"** marks numbers not yet measured on the target laptop. Phase 0 of the roadmap replaces them.
- **Licenses and free tiers** were checked on 22 December 2026, with sources listed in the system overview. Check them again before a commercial release.

## Interactive overview in Bangla

[workflow.html](workflow.html) is a one-page interactive overview of this design, written in Bangla for non-technical readers. It shows the eight stages, the three branches and the agent core. Click a box to see what it does, its inputs, outputs, time and fallback. Scenario buttons show how work continues when cloud quota runs out, Ollama is down, the voice fails, a render fails or a guardrail catches a wrong fact. It also has the 20-second reel timeline and the main hardware limits. The page summarises these documents; where the two differ, these documents are the reference.
