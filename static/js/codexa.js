(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const csrf = () => (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || ($('[name=csrfmiddlewaretoken]') || {}).value;

  // Theme toggle
  $$("[data-theme-toggle]").forEach(b => b.addEventListener("click", () => {
    const dark = document.documentElement.classList.toggle("dark");
    try { localStorage.setItem("cdx-theme", dark ? "dark" : "light"); } catch (e) {}
  }));

  // Dropdowns
  $$("[data-dropdown]").forEach(dd => {
    const btn = $("[data-dropdown-toggle]", dd), panel = $(".dropdown-panel", dd);
    btn.addEventListener("click", e => { e.stopPropagation(); const open = panel.classList.toggle("hidden") === false; btn.setAttribute("aria-expanded", open); });
  });
  document.addEventListener("click", e => $$(".dropdown-panel").forEach(p => { if (!p.parentElement.contains(e.target)) p.classList.add("hidden"); }));
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") $$(".dropdown-panel, .ac-panel").forEach(p => p.classList.add("hidden"));
    if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); const q = $("#q"); q && q.focus(); }
  });

  // Collapse filter panels on small screens
  if (matchMedia("(max-width: 1023px)").matches) $$("details[data-mobile-collapse]").forEach(d => (d.open = false));

  // Toast auto-dismiss
  setTimeout(() => $$(".toast").forEach(t => { t.style.transition = "opacity .4s"; t.style.opacity = "0"; setTimeout(() => t.remove(), 400); }), 6000);

  // Search autocomplete
  $$("[data-autocomplete]").forEach(form => {
    const input = $("input[name=q]", form), panel = $(".ac-panel", form);
    let timer, idx = -1;
    const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
    input.addEventListener("input", () => {
      clearTimeout(timer);
      const q = input.value.trim();
      if (q.length < 2) { panel.classList.add("hidden"); return; }
      timer = setTimeout(async () => {
        const r = await fetch(`/search/autocomplete/?q=${encodeURIComponent(q)}`);
        const { results } = await r.json();
        idx = -1;
        if (!results.length) { panel.innerHTML = `<div class="px-4 py-3 text-sm text-muted">No matches - press Enter to search all items</div>`; }
        else panel.innerHTML = results.map(x => x.type === "category"
          ? `<a href="${esc(x.url)}" class="ac-item flex items-center gap-3 px-4 py-2.5 text-sm hover:bg-raised"><span class="chip">Category</span>${esc(x.label)}</a>`
          : `<a href="${esc(x.url)}" class="ac-item flex items-center gap-3 px-4 py-2.5 hover:bg-raised">${x.thumb ? `<img src="${esc(x.thumb)}" class="h-9 w-12 rounded-md object-cover" alt="">` : `<span class="h-9 w-12 rounded-md bg-raised"></span>`}<span class="min-w-0 flex-1"><span class="block truncate text-sm font-medium">${esc(x.label)}</span><span class="block text-xs text-muted">by ${esc(x.vendor)}</span></span><span class="text-sm font-semibold">$${esc(x.price)}</span></a>`).join("");
        panel.classList.remove("hidden");
      }, 160);
    });
    input.addEventListener("keydown", e => {
      const items = $$(".ac-item", panel);
      if (!items.length || panel.classList.contains("hidden")) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        idx = (idx + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        items.forEach((it, i) => it.classList.toggle("bg-raised", i === idx));
      } else if (e.key === "Enter" && idx >= 0) { e.preventDefault(); location.href = items[idx].href; }
    });
    document.addEventListener("click", e => { if (!form.contains(e.target)) panel.classList.add("hidden"); });
  });

  // Gallery
  $$("[data-gallery]").forEach(g => {
    const main = $("[data-gallery-main]", g);
    $$("[data-gallery-thumb]", g).forEach(t => t.addEventListener("click", () => {
      main.src = t.dataset.src;
      $$("[data-gallery-thumb]", g).forEach(x => x.classList.remove("ring-2", "ring-brand"));
      t.classList.add("ring-2", "ring-brand");
    }));
  });

  // Full-screen screenshot viewer (item pages)
  const shots = $("[data-shots]");
  if (shots && shots.showModal) {
    const items = $$("[data-shot]", shots), img = $("[data-shots-img]", shots), cap = $("[data-shots-caption]", shots), count = $("[data-shots-count]", shots);
    let i = 0;
    const show = (n) => {
      if (!items.length) return;
      i = (n + items.length) % items.length;
      const t = items[i];
      img.src = t.dataset.src; img.alt = t.dataset.caption || `Screenshot ${i + 1}`;
      cap.textContent = t.dataset.caption || ""; count.textContent = `${i + 1} / ${items.length}`;
      items.forEach((x, k) => x.classList.toggle("is-active", k === i));
      t.scrollIntoView({ block: "nearest", inline: "center" });
    };
    const open = (src) => { const k = items.findIndex(t => t.dataset.src === src); show(k < 0 ? 0 : k); shots.showModal(); document.documentElement.style.overflow = "hidden"; };
    $$("[data-shots-open]").forEach(b => b.addEventListener("click", () => open(($("[data-gallery-main]") || {}).getAttribute?.("src"))));
    const main = $("[data-gallery-main]");
    if (main) { main.style.cursor = "zoom-in"; main.addEventListener("click", () => open(main.getAttribute("src"))); }
    items.forEach((t, k) => t.addEventListener("click", () => show(k)));
    $("[data-shots-prev]", shots).addEventListener("click", () => show(i - 1));
    $("[data-shots-next]", shots).addEventListener("click", () => show(i + 1));
    $("[data-shots-close]", shots).addEventListener("click", () => shots.close());
    shots.addEventListener("close", () => { document.documentElement.style.overflow = ""; });
    shots.addEventListener("keydown", (e) => { if (e.key === "ArrowLeft") show(i - 1); if (e.key === "ArrowRight") show(i + 1); });
    shots.addEventListener("click", (e) => { if (e.target === shots) shots.close(); });
    let x0 = null;
    img.addEventListener("touchstart", (e) => { x0 = e.touches[0].clientX; }, { passive: true });
    img.addEventListener("touchend", (e) => { if (x0 === null) return; const dx = e.changedTouches[0].clientX - x0; if (Math.abs(dx) > 40) show(i + (dx < 0 ? 1 : -1)); x0 = null; });
  }

  // Tabs
  $$("[data-tabs]").forEach(tabs => {
    const btns = $$("[data-tab]", tabs);
    const show = id => {
      btns.forEach(b => b.classList.toggle("tab-active", b.dataset.tab === id));
      $$("[data-panel]", tabs).forEach(p => p.classList.toggle("hidden", p.dataset.panel !== id));
    };
    btns.forEach(b => b.addEventListener("click", () => { show(b.dataset.tab); history.replaceState(null, "", "#" + b.dataset.tab); }));
    const initial = location.hash.slice(1);
    if (initial && btns.some(b => b.dataset.tab === initial)) show(initial);
  });

  // Licence picker on product page
  $$("[data-licence-picker]").forEach(box => {
    const out = $("[data-licence-price]", box);
    const ext = $("[data-extend-support]", box), sp = $("[data-support-price]", box);
    const sync = () => {
      const r = $("input[name=licence_type]:checked", box);
      if (!r || !out) return;
      const withSupport = ext && ext.checked && r.dataset.priceSupport;
      out.textContent = withSupport ? r.dataset.priceSupport : r.dataset.price;
      if (sp && r.dataset.support) sp.textContent = r.dataset.support;
    };
    $$("input[name=licence_type]", box).forEach(r => r.addEventListener("change", sync));
    if (ext) ext.addEventListener("change", sync);
  });

  // AJAX wishlist hearts
  $$("[data-wishlist]").forEach(f => f.addEventListener("submit", async e => {
    e.preventDefault();
    const r = await fetch(f.action, { method: "POST", headers: { "X-CSRFToken": csrf(), "X-Requested-With": "XMLHttpRequest" } });
    if (r.status === 200) { const d = await r.json(); f.querySelector("button").classList.toggle("text-rose-500", d.in_wishlist); f.querySelector("button").setAttribute("aria-pressed", d.in_wishlist); const s = f.querySelector("svg"); if (s) s.setAttribute("fill", d.in_wishlist ? "currentColor" : "none"); }
    else location.href = "/accounts/login/?next=" + encodeURIComponent(location.pathname);
  }));

  // Copy buttons
  $$("[data-copy]").forEach(b => b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); const t = b.textContent; b.textContent = "Copied"; setTimeout(() => (b.textContent = t), 1400); } catch (e) {}
  }));

  // Gateway selector reveals M-Pesa fields
  $$("[data-gateway-select]").forEach(box => {
    const sync = () => {
      const v = ($("input[name=gateway]:checked", box) || {}).value;
      $$("[data-gateway-fields]").forEach(el => el.classList.toggle("hidden", el.dataset.gatewayFields !== v));
    };
    $$("input[name=gateway]", box).forEach(r => r.addEventListener("change", sync)); sync();
  });

  // Payment status polling (M-Pesa STK)
  const poll = $("[data-poll-status]");
  if (poll) {
    let tries = 0;
    const tick = async () => {
      tries++;
      try {
        const r = await fetch(poll.dataset.pollStatus + "?format=json", { headers: { Accept: "application/json" } });
        const d = await r.json();
        if (d.status === "succeeded") { location.href = d.order_url; return; }
        if (["failed", "cancelled", "expired"].includes(d.status)) { location.reload(); return; }
      } catch (e) {}
      if (tries < 60) setTimeout(tick, tries < 10 ? 3000 : 6000);
    };
    setTimeout(tick, 4000);
  }

  // Resumable chunked uploader for large product files
  $$("[data-chunk-upload]").forEach(box => {
    const input = $("input[type=file]", box), bar = $("[data-progress]", box), label = $("[data-progress-label]", box), tokenField = $("input[name=upload_token]");
    const chunkSize = parseInt(box.dataset.chunkSize, 10) || 8 * 1024 * 1024;
    input.addEventListener("change", async () => {
      const file = input.files[0];
      if (!file || file.size < 20 * 1024 * 1024) return; // small files go with the normal form submit
      const key = `cdx-up-${file.name}-${file.size}-${file.lastModified}`;
      let uid = localStorage.getItem(key) || "", offset = 0;
      const send = async (fd) => (await fetch(box.dataset.chunkUpload, { method: "POST", body: fd, headers: { "X-CSRFToken": csrf() } })).json();
      const probe = new FormData(); probe.append("uid", uid); probe.append("filename", file.name); probe.append("total", file.size); probe.append("offset", 0);
      const p = await send(probe); uid = p.uid; offset = p.received || 0; localStorage.setItem(key, uid);
      box.classList.add("uploading");
      while (offset < file.size) {
        const fd = new FormData();
        fd.append("uid", uid); fd.append("filename", file.name); fd.append("total", file.size); fd.append("offset", offset);
        fd.append("chunk", file.slice(offset, offset + chunkSize), file.name);
        let res;
        try { res = await send(fd); } catch (e) { label.textContent = "Connection lost - retrying…"; await new Promise(r => setTimeout(r, 3000)); continue; }
        offset = res.received;
        const pct = Math.round(offset / file.size * 100);
        bar.style.width = pct + "%"; label.textContent = `${pct}% uploaded (${(offset / 1048576).toFixed(1)} / ${(file.size / 1048576).toFixed(1)} MB)`;
      }
      localStorage.removeItem(key);
      tokenField.value = uid;
      input.value = ""; // don't re-send the big file with the form
      label.textContent = "Upload complete ✓ - now save the version.";
    });
  });

  // Simple SVG charts (no external library): <div data-chart='[{"day":..,"value":..}]' data-key="revenue">
  $$("[data-chart]").forEach(el => {
    const data = JSON.parse(el.dataset.chart || "[]"), key = el.dataset.key || "value";
    if (!data.length) { el.innerHTML = `<div class="grid h-full place-items-center text-sm text-muted">No data yet</div>`; return; }
    const W = 600, H = 180, P = 8, max = Math.max(...data.map(d => +d[key] || 0), 1);
    const step = data.length > 1 ? (W - P * 2) / (data.length - 1) : 0;
    const pts = data.map((d, i) => [P + i * step, H - P - ((+d[key] || 0) / max) * (H - P * 2)]);
    const line = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
    const area = line + ` L ${pts[pts.length - 1][0]} ${H - P} L ${pts[0][0]} ${H - P} Z`;
    const gid = "g" + Math.random().toString(36).slice(2, 7);
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" class="h-full w-full" role="img" aria-label="${key} chart">
      <defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#6366F1" stop-opacity=".35"/><stop offset="1" stop-color="#6366F1" stop-opacity="0"/></linearGradient></defs>
      <path d="${area}" fill="url(#${gid})"/><path d="${line}" fill="none" stroke="#6366F1" stroke-width="2.5" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>
      ${pts.map((p, i) => `<circle cx="${p[0]}" cy="${p[1]}" r="3" fill="#6366F1" vector-effect="non-scaling-stroke"><title>${data[i].day}: ${data[i][key]}</title></circle>`).join("")}
    </svg>`;
  });

  // Hero "what we offer" showcase: auto-rotates; pauses on hover/focus/hidden tab; tabs + arrow keys; honours reduced motion
  $$("[data-offer]").forEach(box => {
    const slides = $$("[data-offer-slide]", box), tabs = $$("[data-offer-tab]", box), idxEl = $("[data-offer-index]", box), toggle = $("[data-offer-toggle]", box);
    const MS = 6000, reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let i = 0, timer = null, userPaused = reduce, hoverPaused = false;
    box.style.setProperty("--offer-ms", MS + "ms");
    const show = (n, focus) => {
      i = (n + slides.length) % slides.length;
      slides.forEach((s, k) => { s.classList.toggle("is-active", k === i); s.setAttribute("aria-hidden", k === i ? "false" : "true"); s.inert = k !== i; });
      tabs.forEach((t, k) => {
        t.classList.toggle("is-done", k < i); t.setAttribute("aria-selected", k === i ? "true" : "false"); t.tabIndex = k === i ? 0 : -1;
        t.classList.remove("is-active"); if (k === i) { void t.offsetWidth; t.classList.add("is-active"); }  // restart progress animation
      });
      if (idxEl) idxEl.textContent = i + 1;
      if (focus) tabs[i].focus();
      schedule();
    };
    const schedule = () => {
      clearTimeout(timer);
      const paused = userPaused || hoverPaused || document.hidden;
      box.classList.toggle("is-paused", paused);
      if (!paused) timer = setTimeout(() => show(i + 1), MS);
    };
    tabs.forEach((t, k) => {
      t.addEventListener("click", () => show(k));
      t.addEventListener("keydown", e => {
        if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); show(i + (e.key === "ArrowRight" ? 1 : -1), true); }
      });
    });
    box.addEventListener("mouseenter", () => { hoverPaused = true; schedule(); });
    box.addEventListener("mouseleave", () => { hoverPaused = false; schedule(); });
    box.addEventListener("focusin", () => { hoverPaused = true; schedule(); });
    box.addEventListener("focusout", e => { if (!box.contains(e.relatedTarget)) { hoverPaused = false; schedule(); } });
    document.addEventListener("visibilitychange", schedule);
    const setToggle = () => { toggle.textContent = userPaused ? "▶" : "❚❚"; toggle.setAttribute("aria-label", userPaused ? "Play" : "Pause"); };
    toggle && toggle.addEventListener("click", () => { userPaused = !userPaused; setToggle(); schedule(); });
    let x0 = null;  // swipe on touch screens
    box.addEventListener("touchstart", e => (x0 = e.touches[0].clientX), { passive: true });
    box.addEventListener("touchend", e => { if (x0 === null) return; const dx = e.changedTouches[0].clientX - x0; if (Math.abs(dx) > 40) show(i + (dx < 0 ? 1 : -1)); x0 = null; });
    toggle && setToggle();
    show(0);
  });

  // AI listing assistant: fills the product form with a draft the vendor reviews before saving
  $$("[data-ai-assistant]").forEach(box => {
    const btn = $("[data-ai-run]", box), status = $("[data-ai-status]", box);
    const setStatus = (msg, cls) => { status.textContent = msg; status.className = "mt-2 text-sm " + (cls || ""); };
    btn.addEventListener("click", async () => {
      const fd = new FormData();
      fd.append("notes", $("[data-ai-notes]", box).value);
      fd.append("title", ($("#id_title") || {}).value || "");
      fd.append("category", ($("#id_primary_category") || {}).value || "");
      if (btn.dataset.product) fd.append("product", btn.dataset.product);
      const pkg = $("[data-ai-package]", box);
      if (pkg && pkg.files[0]) fd.append("package", pkg.files[0]);
      btn.disabled = true; setStatus("Drafting your listing… this can take up to a minute.", "text-muted");
      try {
        const r = await fetch(box.dataset.endpoint, { method: "POST", body: fd, headers: { "X-CSRFToken": csrf() } });
        const data = await r.json();
        if (!r.ok) throw new Error(data.error || "Something went wrong.");
        const d = data.draft, set = (id, v) => { const el = $("#id_" + id); if (el && v !== undefined && v !== null && String(v).trim()) { el.value = Array.isArray(v) ? v.join(id === "tag_names" ? ", " : "\n") : v; el.classList.add("ring-2", "ring-brand/40"); } };
        if (!($("#id_title") || {}).value) set("title", d.title);
        set("short_description", d.short_description); set("description", d.description_html); set("features", d.features);
        set("requirements", d.requirements); set("tag_names", d.tags); set("keywords", d.keywords); set("seo_title", d.seo_title);
        set("seo_description", d.seo_description); set("languages", d.languages); set("frameworks", d.frameworks);
        set("platforms", d.platforms); set("compatible_with", d.compatible_with);
        setStatus((data.ai ? "✦ Draft generated with AI" : "Draft generated from your notes/package") + " - highlighted fields were filled. Review and edit, then save.", "text-emerald-600");
      } catch (e) { setStatus(e.message, "text-rose-500"); }
      btn.disabled = false;
    });
  });

  // Item editor: show system/plugin sections for the chosen item type (falls back to the category default)
  const typeSel = $("#id_item_type"), catSel = $("#id_primary_category");
  if (typeSel && $$("[data-show-for]").length) {
    const catDefaults = JSON.parse((document.getElementById("category-types") || {}).textContent || "{}");
    const sync = () => {
      const t = typeSel.value || catDefaults[(catSel || {}).value] || "";
      $$("[data-show-for]").forEach(el => el.classList.toggle("hidden", !el.dataset.showFor.split(" ").includes(t)));
    };
    typeSel.addEventListener("change", sync); catSel && catSel.addEventListener("change", sync); sync();
  }

  // Compatibility editor rows
  $$("[data-compat-editor]").forEach(form => {
    const template = $$("[data-compat-row]", form).pop();
    form.addEventListener("click", e => {
      if (e.target.matches("[data-compat-remove]")) { const rows = $$("[data-compat-row]", form); if (rows.length > 1) e.target.closest("[data-compat-row]").remove(); else $$("input,select", rows[0]).forEach(i => (i.value = "")); }
      if (e.target.matches("[data-compat-add]")) { const c = template.cloneNode(true); $$("input,select", c).forEach(i => (i.value = "")); $$(".chip", c).forEach(x => x.remove()); e.target.parentElement.before(c); }
    });
  });

  // Device switcher for live preview
  $$("[data-device]").forEach(b => b.addEventListener("click", () => {
    const frame = $("#preview-frame");
    frame.style.width = { desktop: "100%", tablet: "820px", mobile: "390px" }[b.dataset.device];
    $$("[data-device]").forEach(x => x.classList.toggle("chip-active", x === b));
  }));

  // PWA
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
})();
