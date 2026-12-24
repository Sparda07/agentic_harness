# Complete content workflow

> AI Content Generation Harness · architecture blueprint · draft 0.1 · reviewed 22 December 2026

## Purpose

This document follows a campaign from the first form field to an approved file in the Asset Library, across all eight stages. Stages 5, 6 and 7 have their own detailed documents; this one shows how they fit together.

## The workflow at a glance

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

| Stage | Owner | Output | Typical time on this laptop (estimate) |
|---|---|---|---|
| 1 · Campaign brief | Content Studio, API Server | CampaignBrief, job | 2–5 min of the user's time |
| 2 · Brand context | Brand Context Builder | BrandContextPack, brand snapshot | under 1 s |
| 3 · AI content planning | Job Worker + Ollama | Validated ContentPlan | 3–5 min |
| 4 · Routing and orchestration | Orchestrator | Task graph | under 1 s |
| 5 · Static images | Image pipeline | Final images | 10–40 s per image with a hosted provider |
| 6 · 20-second reel | Reel pipeline | Final MP4 | 4–8 min per reel |
| 7 · Quality control | QC Engine | QC report | seconds |
| 8 · Review and export | Content Studio | Approved assets | the user's time |

## Stage 1 · Campaign brief

The user opens the Content Studio, picks a brand (which selects the company) and creates a campaign.

| Field | Required | Notes |
|---|---|---|
| Company, brand | Yes | Chosen from existing profiles; this loads the brand profile |
| Product or service | Yes | Free text, or a product from the brand's catalog (brings its photos) |
| Campaign objective | Yes | Awareness, engagement, leads, sales, event sign-ups |
| Target audience | Yes | Prefilled from the brand profile; editable per campaign |
| Platforms | Yes | Facebook, Instagram, LinkedIn, YouTube, TikTok (one or more) |
| Language | Yes | English, Bangla, or both (each gets its own copy, not a translation of the other) |
| Content types | Yes | Static image, poster, reel, text only, in any combination |
| Tone and style | No | Prefilled from the brand voice; per-campaign override |
| Campaign message | Yes | The one thing the audience should remember |
| Call to action | Yes | For example "Apply by 15 January" or "Order on WhatsApp" |
| Locked text | No | Exact wording the AI must use unchanged: prices, dates, legal lines, slogans |
| Visual source | No | AI scene, product photo, or template only (per deliverable) |

The API Server validates the brief. Required fields must be present, the platforms must suit the content types, and dates in locked text must be valid. It then stores the campaign and creates a job with a unique `Idempotency-Key`, so double-clicking "Generate" creates one job, not two.

## Stage 2 · Brand profile and context

Each company can have several brands. Each brand has one profile:

| Profile section | Contents | Used by |
|---|---|---|
| Identity | Company name, brand name, short description, products | LLM, templates |
| Visual | Logo files (light and dark variants), primary and secondary colors (hex), fonts with Bangla-capable fallbacks, template set | Template Renderer, QC |
| Voice | Tone words, sentence style, formality, words to use and avoid, emoji policy | LLM |
| Audience | Segments, pains, motivations | LLM |
| Guidelines | Do and don't rules, legal lines, banned claims | LLM, QC |
| Visual style | Preferred style words ("bright daylight, real people, clean backgrounds"), negative style words | Image Provider Router |
| Product images | Photos with tags | Image pipeline, reels |
| Approved content | Past approved captions and posts | LLM few-shot examples |
| Data policy | `local_only`, `hosted_images` or `hosted_all` | Image Provider Router, any hosted adapter |

### How brand context reaches the AI pipeline

```mermaid
flowchart LR
    %% How brand context reaches each engine. Explained in docs/workflows/complete-content-workflow.md
    subgraph PROFILE["Brand profile · stored locally"]
        voice["Voice and tone rules"]
        visual["Logo · colors · fonts"]
        vstyle["Preferred visual style"]
        audience["Audience · products"]
        examples["Approved past content"]
        rules["Do and don't list"]
    end

    builder["Brand Context Builder<br/>select · trim · snapshot"]

    llmpack["LLM pack<br/>about 800 tokens of text"]
    imgpack["Image style pack<br/>style keywords + negatives"]
    renderpack["Render pack<br/>logo files · hex colors · font files"]
    qcpack["QC rules<br/>required logo · palette · banned words"]

    ollama["Ollama planning"]
    router["Image Provider Router"]
    render["Template Renderer"]
    qc["QC Engine"]

    PROFILE --> builder
    builder --> llmpack --> ollama
    builder --> imgpack --> router
    builder --> renderpack --> render
    builder --> qcpack --> qc

    classDef be fill:#EDE7F6,stroke:#5E35B1,color:#311B92
    classDef ailocal fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20
    classDef proc fill:#E0F7FA,stroke:#00838F,color:#004D40
    classDef store fill:#ECEFF1,stroke:#455A64,color:#263238

    class voice,visual,vstyle,audience,examples,rules store
    class builder,llmpack,imgpack,renderpack,qcpack be
    class ollama,router ailocal
    class render,qc proc
```

The Brand Context Builder never hands an engine the whole profile. It builds four packs for each job:

- **LLM pack** (about 800 tokens): brand voice, audience, do and don't rules, locked text, and two or three short approved examples chosen to match the platform and language. Small models follow short, concrete instructions better than long brand books.
- **Image style pack**: style keywords and negative prompts. Brand names, prices and client details are left out, because this text may go to a hosted provider.
- **Render pack**: file paths of the logo variants and fonts, hex colors and the template id. These never pass through an AI model.
- **QC rules**: required logo, palette, banned words, platform limits.

The packs, plus the profile version, are stored in the job's `brand_snapshot`. If someone edits the brand next week, this job can still be reproduced and audited exactly.

## Stage 3 · AI content planning

The Job Worker calls Ollama (Qwen3 4B) in **two short steps** instead of one long one. Small models make fewer JSON mistakes in short answers, and a failed step is cheaper to retry.

1. **Concepts**: three creative concepts, each with a hook and a one-line idea. The best one is picked by the model, or by the user if "let me choose" is on.
2. **Details per deliverable**: captions, hashtags, image prompts, voice lines and the storyboard for the chosen concept.

Each call sends the system prompt, the LLM pack, the brief and a JSON schema in Ollama's `format` field. Thinking mode is off (`think: false`), temperature is about 0.4 and the context is 8k. Example of a validated plan, shortened:

```json
{
  "concept": {
    "title": "Spring admission, open doors",
    "hook_en": "Your next chapter starts this spring.",
    "hook_bn": "তোমার নতুন অধ্যায় শুরু হোক এই বসন্তে।"
  },
  "deliverables": [
    {
      "id": "ig_post_1",
      "type": "image",
      "platform": "instagram",
      "size": "1080x1350",
      "headline": "Admissions open · Spring 2027",
      "subline": "Undergraduate and diploma programs",
      "cta": "Apply by 15 January",
      "visual_source": "ai_scene",
      "image_prompt": "students walking through a sunlit modern campus courtyard, candid, natural light, no text",
      "negative_prompt": "text, letters, watermark, logo, distorted hands",
      "caption": "…",
      "hashtags": ["#Admission2027", "#StudyInDhaka"]
    },
    {
      "id": "reel_1",
      "type": "reel",
      "platform": "instagram",
      "language": "bn",
      "music_mood": "uplifting",
      "scenes": [
        {"n": 1, "role": "hook", "target_s": 4, "voice": "…", "on_screen": "…", "image_prompt": "…"},
        {"n": 2, "role": "product", "target_s": 5, "voice": "…", "on_screen": "…", "image_prompt": "…"},
        {"n": 3, "role": "benefits", "target_s": 6, "voice": "…", "on_screen": "…", "image_prompt": "…"},
        {"n": 4, "role": "cta", "target_s": 5, "voice": "…", "on_screen": "…", "image_prompt": null}
      ],
      "caption": "…",
      "hashtags": ["…"]
    }
  ]
}
```

The sample values above are illustrative.

**Validation before anything is generated**:

- The JSON parses and matches the schema (Pydantic).
- Locked text appears exactly as given.
- Text lengths fit the template slots and platform limits. For example, Instagram allows 2,200 caption characters and 30 hashtags. Platform limits live in a configuration file because platforms change them.
- Voice lines fit the per-scene word or character budget (see [reel-generation-workflow.md](reel-generation-workflow.md)).
- Bangla deliverables are mostly Bengali script. The check is the share of characters in the Unicode range U+0980–U+09FF.
- No banned words or claims appear.
- Image prompts contain no brand names or prices, and ask for no text in the picture.

A failure sends a **repair prompt** with the exact errors (at most two attempts). If it still fails, the Studio opens the **fallback plan**: a form prefilled with template copy built from the brief, which the user completes. The rest of the pipeline then runs as normal.

## Stage 4 · Routing and orchestration

The Orchestrator turns each deliverable into a branch of tasks:

| Deliverable type | Branch | Tasks |
|---|---|---|
| Static image, poster, promotional graphic | A · image pipeline | background (or product photo) → process → compose → export sizes → QC |
| 20-second reel | B · reel pipeline | 4 scene visuals, 4 voice lines → timing → subtitles, audio mix, scene motion → compose → QC |
| Captions, hashtags, scripts only | C · text pipeline | text finalize → text QC |

Example task graph for one post, one reel and captions:

```mermaid
flowchart LR
    %% Example task graph for one campaign with one post, one reel and captions. Explained in docs/workflows/complete-content-workflow.md
    plan["plan.concepts<br/>plan.details<br/>lane: llm"]
    tx["text.captions<br/>lane: llm"]
    qt["qc.text<br/>lane: light"]
    ib["image.background<br/>lane: net"]
    ic["image.compose<br/>lane: light"]
    qi["qc.image<br/>lane: light"]
    rb["reel.scene_visuals ×4<br/>lane: net"]
    rv["reel.voice ×4<br/>lane: light"]
    rt["reel.timing<br/>lane: light"]
    rs["reel.subtitles<br/>lane: light"]
    ra["reel.audio_mix<br/>lane: cpu"]
    rm["reel.scene_motion ×4<br/>lane: cpu"]
    rc["reel.compose<br/>lane: cpu"]
    qr["qc.reel<br/>lane: light"]

    plan --> tx
    tx --> qt
    plan --> ib
    ib --> ic
    ic --> qi
    plan --> rb
    plan --> rv
    rv --> rt
    rb --> rm
    rt --> rm
    rt --> rs
    rt --> ra
    rm --> rc
    rs --> rc
    ra --> rc
    rc --> qr

    classDef ailocal fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20
    classDef hosted fill:#FFF3E0,stroke:#E65100,color:#BF360C,stroke-dasharray:5 5
    classDef proc fill:#E0F7FA,stroke:#00838F,color:#004D40

    class plan,tx ailocal
    class ib,rb hosted
    class qt,ic,qi,rv,rt,rs,ra,rm,rc,qr proc
```

**Lanes** limit what runs at once on the 4-core laptop: `llm` (Ollama, one at a time), `cpu` (FFmpeg and local image generation, one at a time, not alongside `llm` by default), `net` (hosted API calls, up to two) and `light` (templates, Pillow, Piper, QC, up to two). Hosted image calls therefore overlap with local rendering, but two CPU-heavy jobs never fight over the cores.

**Status** is tracked at three levels:

- **Task**: waiting, queued, running, retry_wait, succeeded, failed, cancelling, cancelled. See [error-handling-workflow.md](error-handling-workflow.md).
- **Deliverable**: generating, qc_failed, pending_review, editing, approved, rejected (see Stage 8).
- **Job**: derived from its deliverables: running, needs_review, completed, partially_failed, failed, cancelled.

The Studio receives events as they happen (`task_started`, `task_progress`, `task_succeeded`, `task_failed`, `deliverable_ready`, `job_completed`) and shows a progress bar and a live log per deliverable.

**Failures, retries and fallbacks** are handled per task, so a failed reel does not hold back the posts. The policies are in [error-handling-workflow.md](error-handling-workflow.md).

## Stage 5 · Static image generation

Campaign brief → image prompt → image provider → retrieval → Pillow processing → logo and typography → resizing → quality validation → final image. Product photos and template-only backgrounds are first-class options, not just fallbacks. Details: [image-generation-workflow.md](image-generation-workflow.md).

## Stage 6 · 20-second reel generation

Script → storyboard → four scenes → visuals → voiceover → subtitles → music → motion and transitions → brand layer → FFmpeg → validation → MP4. Scene lengths are fitted around the measured voiceover so the reel is exactly 20 seconds. Details: [reel-generation-workflow.md](reel-generation-workflow.md).

## Branch C · Text-only content

For captions, hashtags and scripts without visuals:

1. The text is taken from the ContentPlan. If it is needed in both languages, the Bangla and English versions are written separately rather than translated.
2. It is cleaned up: whitespace normalized, duplicate hashtags removed, hashtag count capped per platform, emoji policy applied.
3. Text QC runs: length limits, locked text present, banned words, language share, call to action present.
4. The deliverable goes to review with a copy button per variant.

## Stage 7 · Quality control

Automated checks decide whether a deliverable is regenerated automatically, shown with warnings, or passed to review. Some checks always need a person. Details: [quality-control-workflow.md](quality-control-workflow.md).

## Stage 8 · Review and export

```mermaid
stateDiagram-v2
    %% Lifecycle of one deliverable from generation to the Asset Library. Explained in docs/workflows/quality-control-workflow.md
    [*] --> Generating
    Generating --> QCFailed : blocking check failed
    QCFailed --> Generating : auto-regenerate, max 2
    QCFailed --> PendingReview : attempts used up, flagged
    Generating --> PendingReview : QC passed
    PendingReview --> Editing : user edits text or layout
    Editing --> Generating : re-render affected parts
    PendingReview --> Generating : user asks to regenerate
    PendingReview --> Approved : user approves
    PendingReview --> Rejected : user rejects
    Approved --> [*] : copied to Asset Library
    Rejected --> [*]
```

What the user sees per campaign:

| Feature | Behaviour |
|---|---|
| Content preview | Images at true size and in a phone frame; reels in a player with subtitles; captions per platform |
| Generated captions | Per platform and language, with copy buttons and character counts |
| Generation status | Live per deliverable: queued, running (with step name), needs review, failed (with reason) |
| QC report | Blocking failures and warnings, with the frame or region they refer to |
| Edit | Edit the headline, subline, CTA, caption, hashtags, subtitles or a voice line. Only the affected steps re-run; editing a headline re-renders the template, not the AI background. |
| Regenerate | The whole deliverable or one part: background, copy, voice, music. A new seed is used unless the user pins one. |
| Approve or reject | With an optional note. Rejections are kept to improve prompts and examples. |
| Download | Single files, or a ZIP per campaign with images, MP4s, `captions.txt` and any music attribution text |

Approval copies the files into the **Asset Library** (`library/{brand}/{yyyy-mm}/{deliverable}/`) with `provenance.json`. Approved captions can also become examples in the brand profile, so the plans improve over time.

Publishing to social platforms is manual in the MVP. Some platforms have rules about labelling AI-generated content; the review screen should remind the user to check them.

## Inputs and outputs

| Stage | Input | Output |
|---|---|---|
| 1 | User form, uploads | CampaignBrief, job |
| 2 | Brand profile, assets | BrandContextPack, snapshot |
| 3 | Brief, LLM pack | ContentPlan |
| 4 | ContentPlan | Task graph |
| 5–6 | Plan, packs, providers | Images, reels |
| 7 | Files, rules | QC report |
| 8 | User decisions | Approved assets with provenance |

## Component responsibilities

| Component | Stages |
|---|---|
| Content Studio | 1, 8 |
| API Server | 1, 8 (storing, events, approval) |
| Brand Context Builder | 2 |
| Job Worker + Ollama | 3 |
| Orchestrator | 4 |
| Image pipeline components | 5 |
| Reel pipeline components | 6 |
| QC Engine | 7 |

## Error and fallback handling

| Stage | Failure | Handling |
|---|---|---|
| 1 | Invalid brief | Field errors shown in the form; nothing is queued |
| 1 | Double submit | Same idempotency key returns the existing job |
| 2 | Missing logo or font | Image and reel deliverables are blocked with a fix-it message before any generation; text-only still runs |
| 3 | Ollama offline | Retry with backoff, banner in the Studio, then the manual plan option |
| 3 | Invalid JSON or rule violations | Two repair attempts, then the fallback plan form |
| 4 | Part of the plan missing | Only that branch is blocked |
| 5–6 | Provider, voice or render failure | Per-pipeline fallbacks (see their documents) |
| 7 | Blocking QC failure | Auto-regenerate the failing part, at most twice, then flag for review |
| 8 | User cancels mid-way | Running tasks are stopped, finished deliverables are kept (see [error-handling-workflow.md](error-handling-workflow.md)) |
