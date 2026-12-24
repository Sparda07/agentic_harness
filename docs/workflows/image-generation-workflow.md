# Image generation workflow

> AI Content Generation Harness · architecture blueprint · draft 0.1 · reviewed 22 December 2026

## Purpose

This document describes how one static deliverable is made: a social post, a promotional graphic or a poster. It covers choosing the visual source, the provider fallback chain, typography and logo placement, platform sizes and the image checks. The reel pipeline uses the same steps for its scene visuals.

## The pipeline

```mermaid
flowchart TD
    %% Static image generation workflow with provider fallback. Explained in docs/workflows/image-generation-workflow.md
    brief["Image deliverable<br/>from ContentPlan"]
    src{"Visual source<br/>chosen in brief"}
    prompt["Build image prompt<br/>plan prompt + brand style + negatives"]
    router["Image Provider Router"]
    p1["1 · Cloudflare Workers AI<br/>FLUX.1 schnell · free daily allocation"]
    p2["2 · Hugging Face Inference Providers<br/>small monthly credits"]
    p3["3 · Local CPU Generator<br/>SD 1.5 + LCM · slow · optional"]
    p4["4 · Template-only background<br/>brand colors and patterns · no AI"]
    upload["Product photo<br/>from brand library"]
    cut["Background removal<br/>optional"]
    fetch["Retrieve and verify<br/>decode · size · not blank"]
    pil["Image Processor · Pillow<br/>crop to aspect · color · sharpen"]
    tpl["Template Renderer<br/>logo · headline · CTA · Bangla and English type"]
    resize["Export platform sizes<br/>1080×1080 · 1080×1350 · 1080×1920"]
    qc{"Image QC"}
    final[("Final image<br/>pending review")]
    retry["New seed or next provider<br/>max 2"]

    brief --> src
    src -- "AI scene" --> prompt
    prompt --> router
    src -- "product photo" --> upload
    upload --> cut
    cut --> pil
    src -- "template only" --> p4
    router --> p1
    p1 -. "quota used, error, timeout" .-> p2
    p2 -. "unavailable" .-> p3
    p3 -. "disabled or too slow" .-> p4
    p1 --> fetch
    p2 --> fetch
    p3 --> fetch
    p4 --> pil
    fetch --> pil
    pil --> tpl
    tpl --> resize
    resize --> qc
    qc -- "pass" --> final
    qc -- "fail: picture" --> retry
    retry --> router
    qc -- "fail: layout or text" --> tpl

    classDef be fill:#EDE7F6,stroke:#5E35B1,color:#311B92
    classDef ailocal fill:#E8F5E9,stroke:#2E7D32,color:#1B5E20
    classDef proc fill:#E0F7FA,stroke:#00838F,color:#004D40
    classDef store fill:#ECEFF1,stroke:#455A64,color:#263238
    classDef hosted fill:#FFF3E0,stroke:#E65100,color:#BF360C,stroke-dasharray:5 5
    classDef fail fill:#FFEBEE,stroke:#C62828,color:#B71C1C

    class brief,prompt,router be
    class p1,p2 hosted
    class p3 ailocal
    class p4,upload,cut,fetch,pil,tpl,resize,qc proc
    class final store
    class retry fail
```

The core rule: **AI makes the picture; the template makes the message.** The image model is asked for a scene with no text in it. The logo, headline, call to action, prices, dates and all Bangla text are placed afterwards by the Template Renderer. They are therefore always spelled correctly, sharp and on brand.

## Step by step

| Step | Component | Input | Output | Notes |
|---|---|---|---|---|
| 1 · Deliverable from plan | Job Worker | ContentPlan entry | Image task | Carries headline, subline, CTA, size, visual source, prompt |
| 2 · Choose visual source | Job Worker | Brief setting, available uploads | One of: AI scene, product photo, AI scene + product cutout, template only | Set per deliverable in the brief |
| 3 · Build image prompt | Job Worker | Plan prompt, image style pack | Final prompt + negative prompt | Adds brand style words; strips brand names, prices and client data; adds "no text" |
| 4 · Generate | Image Provider Router | Prompt, aspect, seed | Raw image | Walks the provider chain (below) |
| 5 · Retrieve and verify | Image Processor | Raw bytes | Decoded image | Must decode, meet the minimum size, and not be blank or a single color |
| 6 · Process | Image Processor (Pillow) | Image, crop preset | Cropped, adjusted image | Crop to the template's image box around a focus point; light color and sharpness touch-up |
| 7 · Logo and typography | Template Renderer | Render pack, text fields, processed image | Composed PNG + layout report | HTML/CSS template in headless Edge |
| 8 · Resize and export | Image Processor | Composed PNG | One file per platform size | Re-rendered per size from the template rather than scaled, so text stays crisp |
| 9 · Quality validation | QC Engine | Files, layout report, QC rules | QC report | See "Image checks" |
| 10 · Final image | File Store | Files + report | Deliverable pending review | |

## Visual source options

| Option | When to use | How it works |
|---|---|---|
| AI scene | Lifestyle, mood, campus, events | Steps 3–6 as above |
| Product photo | Exact product appearance matters | The uploaded photo is used directly; no AI touches the product |
| AI scene + product cutout | Product in a fresh setting | Optional local background removal on the product photo; the cutout is placed on an AI background in the template, with a soft shadow |
| Template only | No AI wanted, offline, or quota gone | A brand-colored background with patterns, shapes or a brand texture, all in HTML/CSS |

Product photos and logos are never sent to a hosted generator. A model is never asked to redraw a product, because it would change it.

## Provider chain

| Order | Provider | Model | Runs | Limits and terms (checked 22 December 2026) | License |
|---|---|---|---|---|---|
| 1 | Cloudflare Workers AI | FLUX.1 [schnell] | Hosted | 10,000 neurons per account per day, free; reset 00:00 UTC. Published rate: 4.8 neurons per 512 × 512 tile and 9.6 per step, so about 58 neurons for a 1024 × 1024 image at 4 steps. Free plans get errors, not charges, past the limit. | Apache-2.0 model; Cloudflare's terms apply to the service |
| 2 | Hugging Face Inference Providers | A FLUX or SDXL-class model offered by a provider | Hosted | Free users: $0.10 credit per month, "subject to change" (a handful of images). PRO accounts: $2 per month. | Per model; check each model card |
| 3 | Local CPU Generator (optional) | Stable Diffusion 1.5 + LCM, through ComfyUI CPU mode or FastSD CPU | Local | About 30–90 s per 512–768 px image on this laptop (estimate); needs Ollama unloaded | CreativeML OpenRAIL-M (commercial use allowed with use restrictions) |
| 4 | Template background | None | Local | Instant, always available | Brand's own assets |
| Opt-in | Paid providers, or a rented GPU running ComfyUI | Larger models | Hosted | Pay per image or per hour; verify current prices before enabling | Per model and service |

Public demo Spaces on Hugging Face are deliberately left out of the production chain. They have no service guarantee, share quotas between all visitors, and can change or disappear. They are fine for trying models by hand.

**How the router decides:**

1. Skip any provider not allowed by the brand's data policy (`local_only` skips 1, 2 and paid).
2. Skip any provider whose circuit breaker is open (three consecutive failures, then skipped for 10 minutes).
3. Skip any provider whose tracked usage for the period is above 90% of its known allocation.
4. Call the first remaining provider with a timeout (60 s hosted, 5 minutes local).
5. On timeout, 5xx or network error: retry once on the same provider, then move on. On 429 or quota errors: move on immediately.
6. Log every call in PROVIDER_CALL: provider, model, outcome, latency and units used.

**Caching**: the result is stored under a hash of provider, model, prompt, negative prompt, seed, size and steps. Regenerating with "same seed" or retrying after a later failure costs nothing.

**Sizes**: some hosted endpoints return fixed sizes, often square. The pipeline therefore always treats the generated image as a background to crop or frame, never as a final-size output. For a 1080 × 1920 layout, the template either crops a tall region from the image or frames it with a blurred, extended copy behind it.

## Prompt construction

```text
{scene from the plan}, {image style pack: style keywords}, photographic, high detail,
no text, no letters, no logos
negative: text, letters, watermark, logo, signature, distorted hands, extra fingers,
          {image style pack: negative keywords}
```

The worker removes brand names, prices, phone numbers and personal names from the scene text before it is sent out. Hosted prompts are in English, which these models follow best, even for Bangla campaigns.

## Typography and the brand layer

- Templates are HTML/CSS files with named slots: `logo`, `headline`, `subline`, `cta`, `image`, `badge`, `footer`. Each brand chooses from a shared set or adds its own.
- Fonts come from the render pack. A brand font without Bengali glyphs gets a Bangla-capable fallback, such as Noto Sans Bengali, Hind Siliguri or Anek Bangla (all SIL Open Font License).
- Headless Microsoft Edge, driven by Playwright, does the text shaping, so Bangla conjuncts and vowel signs render correctly. On Windows, Pillow would need libraqm plus a separately installed FriBiDi DLL to do the same. That is why Pillow is not used for text.
- A fitting script in each template shrinks the headline until it fits its box, down to a minimum size. It then reports `overflow: true/false`, the final font sizes and the logo's position in a layout report.
- Safe zones keep text and logos away from the edges where platform buttons and captions cover the image. They are set per platform in configuration and adjusted when platforms change their layout.

## Platform sizes

Common presets, kept in configuration and checked against each platform's current guidance:

| Use | Size (px) | Aspect |
|---|---|---|
| Instagram and Facebook feed, square | 1080 × 1080 | 1:1 |
| Instagram and Facebook feed, portrait | 1080 × 1350 | 4:5 |
| Stories, Reels cover, TikTok, Shorts cover | 1080 × 1920 | 9:16 |
| LinkedIn feed image | 1200 × 1200 or 1200 × 627 | 1:1 or 1.91:1 |
| YouTube thumbnail | 1280 × 720 | 16:9 |
| Poster, print-style | A-series ratio at 300 dpi from a vector-friendly template | per poster |

## Image checks

| Check | Method | Result if it fails |
|---|---|---|
| File decodes, is not empty | Pillow open + verify | Blocking; the router is asked again |
| Exact pixel size per preset | Compare with the preset | Blocking; re-export |
| Not blank or flat | Pixel variance above a threshold | Blocking; new seed or next provider |
| Logo present | Compare the logo box in the final file with the logo mask | Blocking; re-render |
| Text fits | Layout report `overflow` flag | Blocking; shorter copy variant, then flag for edit |
| Brand palette | Dominant colors versus brand palette (color distance) | Warning |
| Banned words in rendered text | Text from the plan versus the QC rules | Blocking |
| Picture quality (AI artifacts, odd hands, unwanted text) | Human review | Regenerate background on request |

## Performance and cost

| Path | Time per image on this laptop (estimate) | Cost |
|---|---|---|
| Cloudflare FLUX.1 schnell + template | 10–30 s | Free within the daily allocation |
| Hugging Face provider + template | 10–40 s | Free within the small monthly credit |
| Local SD 1.5 + LCM + template | 40–120 s | Free; electricity and time |
| Template only | 2–5 s | Free |
| Product photo + template | 3–8 s | Free |

## Inputs and outputs

| Input | Output |
|---|---|
| Plan entry (headline, subline, CTA, prompt, size, visual source) | Final PNG or JPEG per platform size |
| Image style pack, render pack, QC rules | Layout report and QC report |
| Optional product photos | Provenance: provider, model, seed, prompt |

## Component responsibilities

| Component | Responsibility in this pipeline |
|---|---|
| Job Worker | Runs the steps, applies the visual source choice, builds the prompt |
| Image Provider Router | Provider choice, fallback, quota, caching, logging |
| Hosted providers, Local CPU Generator | Background pictures only |
| Image Processor (Pillow) | Verify, crop, adjust, optional background removal |
| Template Renderer | Logo, typography, layout, export per size |
| QC Engine | Automated image checks |

## Error and fallback handling

| Failure | Handling |
|---|---|
| Hosted provider timeout or 5xx | One retry, then the next provider |
| Quota used up (429 or the provider's limit message) | Next provider immediately; the provider is skipped until its reset time |
| Prompt refused by the provider's safety filter | Rewrite the prompt once with the refusal reason; then the next provider; then template background |
| All AI providers unavailable | Template background (or product photo); the deliverable is marked "no AI image" in review |
| Downloaded file corrupt or blank | Treated as a provider failure: new seed, then the next provider |
| Text does not fit | Smaller font, then a shorter variant from the plan, then flagged for edit |
| Font missing a glyph | Bangla fallback font; flagged as a warning |
| Template Renderer crash (Edge failed to start) | Retry once with a fresh browser, then fail the task with the error |
