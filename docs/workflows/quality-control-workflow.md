# Quality control workflow

> AI Content Generation Harness · architecture blueprint · draft 0.1 · reviewed 22 December 2026

## Purpose

This document defines Stage 7: the checks every deliverable passes before a person sees it. It also says which checks a machine can decide and which always need a human. The aim is that reviewers spend their time on taste and accuracy, not on broken files.

## The quality gate

```mermaid
flowchart LR
    %% Quality control stage. Explained in docs/workflows/quality-control-workflow.md
    input["Generated deliverable"]

    subgraph AUTO["Automated · blocking"]
        a1["File integrity<br/>decodes · not empty"]
        a2["Image size and aspect"]
        a3["Video 20 s ± 0.1<br/>1080×1920 · 30 fps"]
        a4["Audio stream present<br/>no long silence"]
        a5["Logo present<br/>in its template slot"]
        a6["Text fits<br/>no overflow · platform limits"]
    end

    subgraph WARN["Automated · warning"]
        w1["Brand palette distance"]
        w2["Subtitle cue vs voice timing"]
        w3["Loudness near target"]
        w4["Banned words and claims"]
        w5["Blank or black frames"]
    end

    subgraph HUMAN["Human review · required"]
        h1["Bangla and English<br/>spelling and tone"]
        h2["Facts: prices, dates, offers"]
        h3["Picture quality<br/>AI artifacts"]
        h4["Music and image rights"]
    end

    regen["Auto-regenerate failed part<br/>max 2, then checked again"]
    decision{"Approve?"}

    input --> AUTO
    AUTO -- "any fail" --> regen
    AUTO -- "all pass" --> WARN
    WARN -- "warnings shown, not blocking" --> HUMAN
    HUMAN --> decision

    classDef proc fill:#E0F7FA,stroke:#00838F,color:#004D40
    classDef human fill:#FCE4EC,stroke:#AD1457,color:#880E4F
    classDef fail fill:#FFEBEE,stroke:#C62828,color:#B71C1C
    classDef warn fill:#FFF8E1,stroke:#F9A825,color:#5D4037

    class input,a1,a2,a3,a4,a5,a6 proc
    class w1,w2,w3,w4,w5 warn
    class h1,h2,h3,h4,decision human
    class regen fail
    style AUTO fill:#F3FCFD,stroke:#00838F
    style WARN fill:#FFFDF5,stroke:#F9A825
    style HUMAN fill:#FFF7FA,stroke:#AD1457
```

Checks fall into three groups:

- **Automated, blocking**: the file is objectively wrong (corrupt, wrong size, wrong length, no logo, text cut off). The failing part is regenerated automatically, at most twice. If it still fails, the deliverable goes to review with a red flag and cannot be approved until fixed or explicitly overridden.
- **Automated, warning**: probably fine, but worth a look (palette drift, loudness, a short silence). Shown to the reviewer; never blocks.
- **Human, required**: things software cannot judge reliably on this hardware: language quality, facts, picture quality and rights.

The QC Engine is checkpoint 4 of the five guardrail checkpoints described in [agent-core.md](../architecture/agent-core.md).

## Check catalog

| Check | Applies to | Method | Group |
|---|---|---|---|
| File integrity: decodes, non-zero size, hash recorded | All | Pillow verify; `ffmpeg -f null` decode; SHA-256 | Blocking |
| Image resolution and aspect | Images | Pixel size against the platform preset | Blocking |
| Video duration | Reels | ffprobe: 20.0 s ± 0.1 s | Blocking |
| Video dimensions and aspect ratio | Reels | ffprobe: 1080 × 1920 (9:16) | Blocking |
| Frame rate and codecs | Reels | ffprobe: 30 fps, H.264 `yuv420p`, AAC | Blocking |
| Audio present | Reels | ffprobe audio stream, 48 kHz | Blocking |
| Missing logo | Images, reels | Compare the template's logo box (sampled frames for reels) with the logo mask | Blocking |
| Text overflow | Images, reel cards | Template Renderer layout report | Blocking |
| Platform text limits | Captions, hashtags | Limits from configuration (for example Instagram: 2,200 characters, 30 hashtags) | Blocking |
| Locked text present and unchanged | All text | Exact string match | Blocking |
| Banned words and claims | All text | Brand and global lists, English and Bangla | Blocking |
| Empty or blank asset | Images, scenes | Pixel variance threshold | Blocking |
| Subtitle synchronization | Reels | Cue times against measured sentence times (within 0.1 s) | Warning |
| Dead air | Reels | `silencedetect` inside voice windows (over 1.0 s) | Warning |
| Black or frozen frames | Reels | `blackdetect`; frame difference on sampled frames | Warning |
| Loudness | Reels | `ebur128` within ± 2 LU of target | Warning |
| Brand palette consistency | Images, reel cards | Dominant colors against brand palette (color distance) | Warning |
| Language share | Bangla deliverables | Share of Bengali-script characters | Warning |
| Voice matches script (optional) | Reels with TTS | faster-whisper transcript against script, English only | Warning |
| Spelling, grammar and tone (Bangla and English) | All text | Human | Human |
| Factual accuracy: prices, dates, offers, names | All | Human | Human |
| Picture quality: AI artifacts, hands, faces, stray text | Images, reel scenes | Human | Human |
| Brand fit beyond rules | All | Human | Human |
| Rights: music license, uploaded photos, people in images | All | Human, helped by the license records | Human |
| Platform AI-labelling rules | All with AI imagery | Human reminder at approval | Human |

## How checks run

1. The QC Engine runs when a deliverable's last generation task succeeds, and again after every edit or regeneration.
2. It loads the QC rules from the job's BrandContextPack, so every check uses the brand profile version the job was made with.
3. Checks run from cheapest to most expensive and stop early on a corrupt file.
4. It writes `qc_report.json` next to the files and a summary on the DELIVERABLE row.

Example report, shortened:

```json
{
  "deliverable_id": "reel_1",
  "result": "warn",
  "checks": [
    {"id": "duration", "result": "pass", "value": 20.01},
    {"id": "dimensions", "result": "pass", "value": "1080x1920"},
    {"id": "logo_present", "result": "pass", "frames": [1.0, 8.0, 18.0]},
    {"id": "loudness", "result": "warn", "value": -16.8, "target": -14.0},
    {"id": "voice_matches_script", "result": "not_run", "reason": "Bangla"}
  ],
  "auto_regenerations": 0
}
```

## Human approval policy

- Every deliverable needs a human **approve** before it reaches the Asset Library or can be downloaded as final.
- Blocking failures can be overridden only with a written reason, which is stored as a REVIEW_EVENT.
- Bangla copy is always read by a fluent speaker: the 4B model's Bangla quality is not trusted without review.
- Anything with prices, dates, offers or legal lines needs its facts confirmed against the brief, which the review screen shows side by side.
- Reviewers see warnings and their evidence (the frame, the region, the measured value), not just a red dot.

## Inputs and outputs

| Input | Output |
|---|---|
| Deliverable files | `qc_report.json` |
| Layout reports, timing plan | Summary on the deliverable (pass, warn, fail) |
| QC rules from the BrandContextPack | Auto-regeneration requests for blocking failures |

## Component responsibilities

| Component | Responsibility |
|---|---|
| QC Engine | Runs automated checks, writes the report, requests regeneration |
| Template Renderer | Supplies layout reports (overflow, logo box) |
| Video Composer | Supplies timing data; runs analysis filters on request |
| Job Worker | Performs auto-regeneration within limits |
| Content Studio | Shows results and evidence; records overrides and approvals |
| Reviewer (a person) | The human checks; final approve or reject |

## Error and fallback handling

| Problem | Handling |
|---|---|
| A check crashes | Marked `not_run` with the error; the deliverable needs explicit human confirmation for that point |
| Auto-regeneration keeps failing | After 2 attempts it stops and goes to review flagged red, with the history of attempts |
| QC rules missing from an old job | Uses the current brand rules and says so in the report |
| False positive (for example a logo check failing on a dark variant) | Override with a reason; rejections and overrides are reviewed to tune thresholds |
