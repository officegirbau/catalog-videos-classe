/* Catàleg de vídeos didàctics — lògica de la interfície */
"use strict";

const $ = (sel) => document.querySelector(sel);

let COURSES = [];
let currentCourse = "tots";
let searchTimer = null;

function toast(msg, ms = 2600) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.add("hidden"), ms);
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Error ${res.status}`);
  return data;
}

/* ---------------- pestanyes ---------------- */

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    $(`#panel-${btn.dataset.tab}`).classList.add("active");
    if (btn.dataset.tab === "catalog") loadCatalog();
    if (btn.dataset.tab === "config") loadConfig();
  });
});

/* ---------------- catàleg ---------------- */

function courseName(id) {
  const c = COURSES.find((c) => c.id === id);
  return c ? c.name : id;
}

async function loadCourses() {
  COURSES = await api("/api/courses");
  const chips = $("#course-chips");
  chips.innerHTML = "";
  const stats = await api("/api/stats");
  const all = [
    { id: "tots", name: `Tots (${stats.tots || 0})` },
    { id: "sense_classificar", name: `Sense classificar (${(stats.revisar || 0) + (stats.sense || 0)})` },
    ...COURSES.map((c) => ({ id: c.id, name: `${c.name} (${stats[c.id] || 0})` })),
  ];
  for (const c of all) {
    const chip = document.createElement("button");
    chip.className = "chip" + (c.id === currentCourse ? " active" : "");
    chip.textContent = c.name;
    chip.addEventListener("click", () => {
      currentCourse = c.id;
      chips.querySelectorAll(".chip").forEach((x) => x.classList.remove("active"));
      chip.classList.add("active");
      loadCatalog();
    });
    chips.appendChild(chip);
  }
}

async function loadCatalog() {
  const q = $("#search").value.trim();
  const params = new URLSearchParams({ course: currentCourse });
  if (q) params.set("q", q);
  let videos;
  try {
    videos = await api(`/api/videos?${params}`);
  } catch (e) {
    toast(`No he pogut carregar el catàleg: ${e.message}`);
    return;
  }
  await loadCourses();
  const box = $("#videos");
  box.innerHTML = "";
  $("#catalog-empty").classList.toggle("hidden", videos.length > 0);
  for (const v of videos) box.appendChild(videoCard(v));
}

function videoCard(v) {
  const el = document.createElement("article");
  el.className = "video" + (v.used ? " used" : "");

  const media = document.createElement("div");
  if (v.thumb) {
    const img = document.createElement("img");
    img.className = "thumb";
    img.src = v.thumb;
    img.alt = "";
    img.loading = "lazy";
    img.onerror = () => { img.replaceWith(thumbPlaceholder()); };
    media.appendChild(img);
  } else {
    media.appendChild(thumbPlaceholder());
  }

  const body = document.createElement("div");

  const title = document.createElement("h3");
  title.textContent = v.title || "Vídeo d'Instagram";
  body.appendChild(title);

  const meta = document.createElement("p");
  meta.className = "meta";
  const bits = [];
  if (v.author) bits.push(`@${v.author}`);
  bits.push(v.message_date ? `Enviat el ${v.message_date.slice(0, 10)}` : "Data desconeguda");
  meta.textContent = bits.join(" · ");
  body.appendChild(meta);

  const embedUrl = instagramEmbedUrl(v.url);
  if (embedUrl) {
    const det = document.createElement("details");
    const sum = document.createElement("summary");
    sum.textContent = "Veure el vídeo aquí";
    const frame = document.createElement("iframe");
    frame.className = "ig-embed";
    frame.src = embedUrl;
    frame.loading = "lazy";
    frame.allowFullscreen = true;
    frame.scrolling = "no";
    frame.title = "Vídeo d'Instagram";
    det.appendChild(sum);
    det.appendChild(frame);
    body.appendChild(det);
  }

  const badgeRow = document.createElement("div");
  const badge = document.createElement("span");
  badge.className = "course-badge" + (v.course === "revisar" ? " review" : "");
  badge.textContent = v.course ? courseName(v.course) : "Pendent de processar";
  badgeRow.appendChild(badge);
  body.appendChild(badgeRow);

  if (v.summary) {
    const p = document.createElement("p");
    p.className = "summary";
    p.textContent = v.summary;
    body.appendChild(p);
  }

  if (v.fitxa) {
    const det = document.createElement("details");
    const sum = document.createElement("summary");
    sum.textContent = "Fitxa didàctica";
    const div = document.createElement("div");
    div.className = "fitxa";
    div.textContent = v.fitxa;
    det.appendChild(sum);
    det.appendChild(div);
    body.appendChild(det);
  }

  if (v.status === "error") {
    const p = document.createElement("p");
    p.className = "summary";
    p.textContent = "⚠ No s'ha pogut processar (revisa la clau d'API i torna-ho a provar).";
    body.appendChild(p);
  }

  if (v.nota_original) {
    const nota = document.createElement("p");
    nota.className = "nota-original";
    nota.textContent = `📝 La teva nota d'WhatsApp: ${v.nota_original}`;
    body.appendChild(nota);
  }

  const actions = document.createElement("div");
  actions.className = "video-actions";

  const fitxaBtn = document.createElement("button");
  fitxaBtn.className = "button small";
  fitxaBtn.textContent = "✨ Generar fitxa amb la IA";
  fitxaBtn.title = "Fa la fitxa didàctica a partir de les teves notes";
  fitxaBtn.addEventListener("click", async () => {
    fitxaBtn.disabled = true;
    fitxaBtn.textContent = "Generant…";
    try {
      const upd = await api(`/api/fitxa/${v.id}`, { method: "POST" });
      toast(upd.course === "revisar"
        ? "La IA encara no en té prou: afegeix més detalls a les notes"
        : "Fitxa generada");
      loadCatalog();
    } catch (e) {
      toast(e.message, 5000);
      fitxaBtn.disabled = false;
      fitxaBtn.textContent = "✨ Generar fitxa amb la IA";
    }
  });
  actions.appendChild(fitxaBtn);

  const open = document.createElement("a");
  open.className = "button small";
  open.href = v.url;
  open.target = "_blank";
  open.rel = "noopener";
  open.textContent = "Obre a Instagram";
  actions.appendChild(open);

  const dl = document.createElement("button");
  dl.className = "button small";
  dl.textContent = "⬇ Baixar vídeo";
  dl.title = "Copia el link i obre Snapinsta per baixar el vídeo";
  dl.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(v.url);
      toast("Link copiat: enganxa'l a Snapinsta");
    } catch {
      toast("Copia el link manualment des d'Instagram");
    }
    window.open("https://snapinsta.app/", "_blank", "noopener");
  });
  actions.appendChild(dl);

  const sel = document.createElement("select");
  sel.title = "Canviar el curs";
  const opt0 = document.createElement("option");
  opt0.value = "";
  opt0.textContent = "Curs…";
  sel.appendChild(opt0);
  for (const c of COURSES) {
    const o = document.createElement("option");
    o.value = c.id;
    o.textContent = c.name;
    sel.appendChild(o);
  }
  if (v.course) sel.value = v.course;
  sel.addEventListener("change", async () => {
    if (!sel.value) return;
    await patchVideo(v.id, { course: sel.value });
    toast("Curs actualitzat");
    loadCatalog();
  });
  actions.appendChild(sel);

  const usedLabel = document.createElement("label");
  usedLabel.className = "used-toggle";
  const used = document.createElement("input");
  used.type = "checkbox";
  used.checked = !!v.used;
  used.addEventListener("change", async () => {
    await patchVideo(v.id, { used: used.checked ? 1 : 0 });
    loadCatalog();
  });
  usedLabel.appendChild(used);
  usedLabel.appendChild(document.createTextNode("Utilitzat a classe"));
  actions.appendChild(usedLabel);

  const del = document.createElement("button");
  del.className = "button small danger";
  del.textContent = "Esborrar";
  del.addEventListener("click", async () => {
    if (!confirm("Segur que vols esborrar aquest vídeo del catàleg?")) return;
    await api(`/api/videos/${v.id}`, { method: "DELETE" });
    toast("Vídeo esborrat");
    loadCatalog();
  });
  actions.appendChild(del);

  body.appendChild(actions);

  const notes = document.createElement("textarea");
  notes.className = "notes";
  notes.placeholder = "Les teves notes (com explotar-lo a classe, recordatoris…)";
  notes.value = v.notes || "";
  notes.addEventListener("change", async () => {
    await patchVideo(v.id, { notes: notes.value });
    toast("Notes desades");
  });
  body.appendChild(notes);

  el.appendChild(media);
  el.appendChild(body);
  return el;
}

function thumbPlaceholder() {
  const d = document.createElement("div");
  d.className = "thumb-placeholder";
  d.textContent = "🎬";
  return d;
}

function instagramEmbedUrl(url) {
  const m = url.match(/^https:\/\/www\.instagram\.com\/(reel|p)\/([^/]+)\//);
  return m ? `https://www.instagram.com/${m[1]}/${m[2]}/embed/` : null;
}

async function patchVideo(id, fields) {
  return api(`/api/videos/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(fields),
  });
}

$("#search").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(loadCatalog, 300);
});

/* ---------------- pujada ---------------- */

const dropzone = $("#dropzone");
const fileInput = $("#file-input");

fileInput.addEventListener("change", () => {
  if (fileInput.files.length) uploadFile(fileInput.files[0]);
});

["dragover", "dragenter"].forEach((ev) =>
  dropzone.addEventListener(ev, (e) => {
    e.preventDefault();
    dropzone.classList.add("drag");
  })
);

["dragleave", "drop"].forEach((ev) =>
  dropzone.addEventListener(ev, (e) => {
    e.preventDefault();
    dropzone.classList.remove("drag");
  })
);

dropzone.addEventListener("drop", (e) => {
  const file = e.dataTransfer.files[0];
  if (file) uploadFile(file);
});

async function uploadFile(file) {
  $("#file-name").textContent = `Fitxer: ${file.name}`;
  const fd = new FormData();
  fd.append("file", file);
  try {
    const res = await api("/api/upload", { method: "POST", body: fd });
    const box = $("#upload-result");
    box.classList.remove("hidden");
    box.innerHTML = `<strong>Fet!</strong> He trobat ${res.links_trobats} links d'Instagram
      (${res.nouvus} de nous al catàleg).`;
    $("#btn-process").disabled = true;
    if (res.nouvus > 0) {
      await runProcess();
    } else {
      $("#process-status").textContent = "Cap vídeo nou: tots ja eren al catàleg.";
      toast("Cap vídeo nou al fitxer");
      await refreshProcessButton();
    }
  } catch (e) {
    toast(`No he pogut llegir el fitxer: ${e.message}`);
  }
}

async function refreshProcessButton() {
  try {
    const stats = await api("/api/stats");
    const btn = $("#btn-process");
    btn.disabled = !stats.pendents;
    if (stats.pendents && !$("#process-status").textContent) {
      $("#process-status").textContent =
        `Hi ha ${stats.pendents} vídeos pendents de processar amb la IA.`;
    }
  } catch {
    $("#btn-process").disabled = true;
  }
}

async function runProcess() {
  const btn = $("#btn-process");
  btn.disabled = true;
  $("#process-status").textContent = "Processant…";
  try {
    let fets = 0;
    let fails = 0;
    let finalMsg = "";
    while (true) {
      const res = await api("/api/process", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ limit: 1 }),
      });
      const progressed = res.processats + res.a_revisar;
      fets += progressed;
      if (progressed === 0 && res.pendents_restants > 0) {
        fails++;
        if (fails >= 3) {
          const err = (res.errors && res.errors[0]) || "error desconegut";
          finalMsg = `Aturat: cap vídeo s'ha pogut processar. Últim error: ${err}`;
          break;
        }
      } else {
        fails = 0;
      }
      if (res.stop) {
        finalMsg = `Aturat: ${(res.errors && res.errors[0]) || "error desconegut"}` +
          (res.pendents_restants > 0 ? ` — en queden ${res.pendents_restants}, pots continuar més tard.` : "");
        break;
      }
      if (res.pendents_restants === 0) {
        finalMsg = `Fet! ${fets} vídeos processats amb la IA.`;
        break;
      }
      $("#process-status").textContent =
        `Processant amb la IA… ${fets} fets, en queden ${res.pendents_restants}. ` +
        `Pots deixar-ho córrer i continuar després: no es perd res.`;
    }
    $("#process-status").textContent = finalMsg;
    toast(finalMsg, 5000);
    document.querySelector('[data-tab="catalog"]').click();
  } catch (e) {
    $("#process-status").textContent = "";
    toast(`Error en processar: ${e.message}`, 6000);
  } finally {
    refreshProcessButton();
  }
}

$("#btn-process").addEventListener("click", runProcess);

/* ---------------- configuració ---------------- */

let PROVIDERS = [];

async function loadConfig() {
  const cfg = await api("/api/config");
  PROVIDERS = cfg.providers || [];
  const sel = $("#provider");
  sel.innerHTML = "";
  for (const p of PROVIDERS) {
    const o = document.createElement("option");
    o.value = p.id;
    o.textContent = p.name;
    sel.appendChild(o);
  }
  sel.value = cfg.provider;
  $("#model").value = cfg.model || "";
  updateKeyHelp();
  const el = $("#key-status");
  const name = PROVIDERS.find((p) => p.id === cfg.provider)?.name || cfg.provider;
  el.textContent = cfg.has_key
    ? `✓ Clau d'API configurada (${name})`
    : `✗ Falta la clau d'API (proveïdor actual: ${name})`;
  el.className = "key-status " + (cfg.has_key ? "ok" : "ko");
}

function updateKeyHelp() {
  const p = PROVIDERS.find((p) => p.id === $("#provider").value);
  if (!p) { $("#key-help").textContent = ""; return; }
  const free = p.id !== "mistral";
  $("#key-help").innerHTML = free
    ? `Crea la clau gratuïta (sense targeta) a <a href="${p.key_url}" target="_blank" rel="noopener">${p.key_url}</a> → <em>Create API key</em>.`
    : `Mistral requereix un pla de pagament; es recomana Gemini o Groq, que són gratuïts. Clau: <a href="${p.key_url}" target="_blank" rel="noopener">${p.key_url}</a>`;
}

$("#provider").addEventListener("change", updateKeyHelp);

$("#btn-save-key").addEventListener("click", async () => {
  const key = $("#api-key").value.trim();
  const model = $("#model").value.trim();
  if (!key) {
    if (!model) { toast("Escriu una clau o un model"); return; }
    if (!PROVIDERS.find((p) => p.id === $("#provider").value)) { toast("Tria un proveïdor"); return; }
    if (!confirm("Vols desar només el model, mantenint la clau actual?")) return;
  }
  try {
    const body = { provider: $("#provider").value };
    if (key) body.api_key = key;
    if (model) body.model = model;
    await api("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    $("#api-key").value = "";
    toast("Configuració desada");
    loadConfig();
  } catch (e) {
    toast(`No s'ha pogut desar: ${e.message}`);
  }
});

/* ---------------- inici ---------------- */

(async function init() {
  try {
    const v = await api("/api/version");
    $("#version").textContent = `Versió ${v.version}`;
  } catch {
    $("#version").textContent = "";
  }
  try {
    await loadCourses();
    await loadCatalog();
    await refreshProcessButton();
  } catch (e) {
    toast(`No he pogut connectar amb el servidor: ${e.message}`, 6000);
  }
})();
