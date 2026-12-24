// Shared by every design. Fills the slots, shrinks each text until it fits its box (down to a minimum size),
// then shrinks again while the copy block runs into the logo or out of its own box,
// and publishes a layout report on window.__layout for the renderer and QC.
(async function () {
  const d = window.__DATA__;
  const W = d.size[0], H = d.size[1], unit = W / 108;
  const pic = d.picture || [W, H];
  const root = document.documentElement.style;
  const hex = (h, a) => { const n = parseInt(h.slice(1), 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`; };
  const c = d.pack.colors, z = d.safe;
  const scale = W / 1080;
  const tall = H / W > 1.5, square = H / W < 1.1;
  document.body.classList.add(tall ? "tall" : square ? "square" : "portrait");
  const vars = {
    "--w": W + "px", "--h": H + "px", "--unit": unit + "px",
    "--pic-w": pic[0] + "px", "--pic-h": pic[1] + "px",
    "--pad-top": z.top * scale + "px", "--pad-right": z.right * scale + "px",
    "--pad-bottom": z.bottom * scale + "px", "--pad-left": z.left * scale + "px",
    "--primary": c.primary, "--secondary": c.secondary, "--accent": c.accent || "#F8BD23",
    "--text-on-dark": c.text_on_dark || "#FFFFFF",
    "--primary-a40": hex(c.primary, 0.4), "--primary-a60": hex(c.primary, 0.6),
    "--primary-a75": hex(c.primary, 0.75), "--primary-a92": hex(c.primary, 0.92),
    "--fade-start": tall ? "40%" : square ? "18%" : "30%",
    "--logo-h": Math.round(76 * scale) + "px",
  };
  for (const [k, v] of Object.entries(vars)) root.setProperty(k, v);

  const bg = document.getElementById("bg"), logo = document.getElementById("logo");
  const loaded = (img) => new Promise((ok) => { if (img.complete && img.naturalWidth) ok(); else { img.onload = ok; img.onerror = ok; } });
  const chipEl = document.getElementById("logo-chip"), logoSrc = d.pack.logo_light || d.pack.logo_dark || "";
  bg.src = d.background;
  if (logoSrc) logo.src = logoSrc;                       // the brand logo
  else if (d.pack.wordmark) { chipEl.classList.add("name"); document.getElementById("wordmark").textContent = d.pack.wordmark; }
  else chipEl.classList.add("none");                     // no brand: no chip at all
  for (const [name, text] of Object.entries(d.slots)) {
    const el = document.querySelector(`[data-slot="${name}"]`);
    if (el) el.textContent = text || "";
  }
  await Promise.all([loaded(bg), logoSrc ? loaded(logo) : Promise.resolve(), document.fonts.ready]);

  // A slot fits when its line boxes stay within max_lines and nothing runs past its width.
  // Line boxes, not scrollHeight: Bangla glyphs reach above and below the line box by design.
  const fits = (el, lim, px) => {
    const cs = getComputedStyle(el);
    const inner = el.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
    const lines = Math.round(inner / (px * lim.line_height));
    const wide = el.scrollWidth > el.clientWidth + 1;
    return lines <= lim.max_lines && !wide;
  };
  const slotEl = (name) => document.querySelector(`[data-slot="${name}"]`);
  const sizes = {}, mins = {};
  let overflow = false;
  for (const [name, lim] of Object.entries(d.limits)) {
    const el = slotEl(name);
    if (!el || !el.textContent.trim()) continue;
    const max = Math.round(lim.max_px * scale), min = Math.round(lim.min_px * scale);
    el.style.lineHeight = String(lim.line_height);
    let px = max;
    el.style.fontSize = px + "px";
    while (!fits(el, lim, px) && px > min) { px = Math.max(px - 2, min); el.style.fontSize = px + "px"; }
    sizes[name] = px; mins[name] = min;
    if (!fits(el, lim, px)) {
      overflow = true;
      el.style.maxHeight = Math.ceil(px * lim.line_height * lim.max_lines) + "px";  // clip, and say so
    }
  }

  // The copy block must not climb into the logo, nor run out of its own box (designs with a fixed copy box).
  const copyEl = document.getElementById("copy");
  const clashes = () => {
    const copy = copyEl.getBoundingClientRect(), chip = chipEl.getBoundingClientRect();
    return (chip.height > 0 && copy.top < chip.bottom + 8) || copyEl.scrollHeight > copyEl.clientHeight + 1;
  };
  for (let guard = 0; guard < 150 && clashes(); guard++) {
    const name = ["headline", "subline", "cta", "footer"].find((n) => sizes[n] !== undefined && sizes[n] > mins[n]);
    if (!name) break;
    sizes[name] = Math.max(sizes[name] - 2, mins[name]);
    slotEl(name).style.fontSize = sizes[name] + "px";
  }
  if (clashes()) overflow = true;

  const box = (el) => { const r = el.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]; };
  const text_boxes = {};
  for (const name of Object.keys(d.slots)) {
    const el = slotEl(name);
    if (el && el.textContent.trim()) text_boxes[name] = box(el);
  }
  window.__layout = { overflow, font_sizes: sizes, min_sizes: mins, logo_box: logoSrc ? box(logo) : box(chipEl), text_boxes,
                      fonts_ok: document.fonts.check(`16px "BrandBangla"`) };
})();
