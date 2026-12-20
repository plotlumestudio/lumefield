/* Lumefield studio, browser side. No framework, no build step. */

const state = {
  moves: [],
  aspects: ["9:16"],
  heights: [1080],
  shots: [],
  seconds: 4,
  xfade: 0.6,
  height: 1080,
  job: null,
  poll: null,
  counter: 0,
};

const $ = (id) => document.getElementById(id);

function banner(message) {
  const node = $("banner");
  if (!message) {
    node.hidden = true;
    node.textContent = "";
    return;
  }
  node.hidden = false;
  node.textContent = message;
}

function formatSeconds(value) {
  return value.toFixed(1).replace(/\.0$/, "") + "s";
}

function bytesLabel(bytes) {
  if (!bytes) return "";
  const mb = bytes / (1024 * 1024);
  return mb >= 1 ? mb.toFixed(1) + " MB" : Math.round(bytes / 1024) + " KB";
}

/* --- boot ---------------------------------------------------------------- */

async function boot() {
  try {
    const [config, health] = await Promise.all([
      fetch("/api/moves").then((r) => r.json()),
      fetch("/api/health").then((r) => r.json()),
    ]);
    state.moves = config.moves;
    state.aspects = config.defaults.aspects;
    state.seconds = config.defaults.seconds;
    state.xfade = config.defaults.xfade;
    $("home-path").textContent = health.home;
    $("engine-note").textContent = "Rendered here with " + shortEngine(health.ffmpeg) + ". Nothing is uploaded.";
  } catch (error) {
    banner("The studio could not reach its own server. Reload the page, or restart `lumefield serve`.");
    return;
  }
  loadSamples();
  buildAspectChips();
  buildHeightChips();
  $("seconds").value = state.seconds;
  $("xfade").value = state.xfade;
  syncSettings();
  wireEvents();
  loadLibrary();
}

async function loadSamples() {
  try {
    const payload = await fetch("/api/examples").then((r) => r.json());
    const examples = payload.examples || [];
    if (!examples.length) return;
    const button = $("samples");
    button.hidden = false;
    button.addEventListener("click", async () => {
      const files = [];
      for (const example of examples) {
        const response = await fetch(example.url);
        const blob = await response.blob();
        files.push(new File([blob], example.name, { type: blob.type || "image/jpeg" }));
      }
      addFiles(files);
      button.hidden = true;
    });
  } catch (error) {
    /* samples are optional */
  }
}

function shortEngine(path) {
  const parts = String(path || "").split("/");
  return parts[parts.length - 1] || "ffmpeg";
}

function buildAspectChips() {
  const box = $("aspects");
  box.innerHTML = "";
  Object.keys({ "9:16": 1, "16:9": 1, "4:5": 1, "1:1": 1 }).forEach((aspect) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip";
    chip.textContent = aspect;
    chip.dataset.aspect = aspect;
    chip.setAttribute("aria-pressed", state.aspects.includes(aspect) ? "true" : "false");
    chip.addEventListener("click", () => toggleAspect(aspect));
    box.appendChild(chip);
  });
}

function buildHeightChips() {
  const box = $("heights");
  box.innerHTML = "";
  [720, 1080, 1440].forEach((height) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "chip";
    chip.textContent = height + "p";
    chip.dataset.height = String(height);
    chip.setAttribute("aria-pressed", state.height === height ? "true" : "false");
    chip.addEventListener("click", () => {
      state.height = height;
      buildHeightChips();
      syncSettings();
    });
    box.appendChild(chip);
  });
}

function toggleAspect(aspect) {
  const index = state.aspects.indexOf(aspect);
  if (index >= 0) {
    if (state.aspects.length === 1) return; // always keep one shape
    state.aspects.splice(index, 1);
  } else {
    if (state.aspects.length >= 3) {
      banner("Three shapes at a time is the limit. Remove one to add another.");
      return;
    }
    state.aspects.push(aspect);
  }
  banner("");
  buildAspectChips();
  syncSettings();
}

/* --- shots --------------------------------------------------------------- */

function addFiles(fileList) {
  const files = Array.from(fileList || []).filter((file) => file.type.startsWith("image/") || /\.(jpe?g|png|webp|bmp|tiff?)$/i.test(file.name));
  if (!files.length) {
    banner("Those files are not photos this build can read.");
    return;
  }
  if (state.shots.length + files.length > 12) {
    banner("Twelve photos per shot list is the limit.");
  }
  files.slice(0, Math.max(0, 12 - state.shots.length)).forEach((file) => {
    state.shots.push({
      key: "shot-" + (++state.counter),
      file,
      url: URL.createObjectURL(file),
      move: state.moves[state.shots.length % state.moves.length].name,
    });
  });
  renderShots();
}

function renderShots() {
  const list = $("shots");
  list.innerHTML = "";
  state.shots.forEach((shot, index) => {
    const item = document.createElement("li");
    item.className = "shot";
    item.draggable = true;
    item.dataset.key = shot.key;
    item.addEventListener("dragstart", (event) => {
      item.classList.add("dragging");
      event.dataTransfer.setData("text/plain", shot.key);
      event.dataTransfer.effectAllowed = "move";
    });
    item.addEventListener("dragend", () => item.classList.remove("dragging"));
    item.addEventListener("dragover", (event) => event.preventDefault());
    item.addEventListener("drop", (event) => {
      event.preventDefault();
      moveShot(event.dataTransfer.getData("text/plain"), index);
    });

    const thumb = document.createElement("img");
    thumb.src = shot.url;
    thumb.alt = "";
    thumb.draggable = false;

    const name = document.createElement("div");
    name.innerHTML = "";
    const title = document.createElement("div");
    title.className = "shot-name";
    title.textContent = shot.file.name;
    const sub = document.createElement("div");
    sub.className = "shot-sub";
    sub.textContent = "Shot " + (index + 1);
    name.append(title, sub);

    const select = document.createElement("select");
    select.setAttribute("aria-label", "Camera move for " + shot.file.name);
    state.moves.forEach((move) => {
      const option = document.createElement("option");
      option.value = move.name;
      option.textContent = move.label;
      if (move.name === shot.move) option.selected = true;
      select.appendChild(option);
    });
    select.addEventListener("change", () => { shot.move = select.value; });

    const tools = document.createElement("div");
    tools.className = "shot-tools";
    tools.appendChild(smallButton("↑", "Move up", () => moveShot(shot.key, index - 1)));
    tools.appendChild(smallButton("↓", "Move down", () => moveShot(shot.key, index + 1)));
    tools.appendChild(smallButton("✕", "Remove", () => removeShot(shot.key)));

    item.append(thumb, name, select, tools);
    list.appendChild(item);
  });
  $("shots-hint").textContent = state.shots.length
    ? state.shots.length + (state.shots.length === 1 ? " photo" : " photos")
    : "Nothing yet";
  syncSettings();
}

function smallButton(label, title, handler) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "icon-button";
  button.textContent = label;
  button.title = title;
  button.setAttribute("aria-label", title);
  button.addEventListener("click", handler);
  return button;
}

function moveShot(key, to) {
  const from = state.shots.findIndex((shot) => shot.key === key);
  if (from < 0 || to < 0 || to >= state.shots.length || from === to) return;
  const [shot] = state.shots.splice(from, 1);
  state.shots.splice(to, 0, shot);
  renderShots();
}

function removeShot(key) {
  const index = state.shots.findIndex((shot) => shot.key === key);
  if (index < 0) return;
  URL.revokeObjectURL(state.shots[index].url);
  state.shots.splice(index, 1);
  renderShots();
}

/* --- settings ------------------------------------------------------------ */

function totalLength() {
  if (!state.shots.length) return 0;
  const raw = state.shots.length * state.seconds;
  return Math.max(state.seconds, raw - state.xfade * (state.shots.length - 1));
}

function sizeFor(aspect) {
  const sizes = { "9:16": [1080, 1920], "16:9": [1920, 1080], "4:5": [1080, 1350], "1:1": [1080, 1080] };
  const [w, h] = sizes[aspect] || [1080, 1920];
  const scale = state.height / Math.min(w, h);
  const even = (value) => Math.round(value * scale / 2) * 2;
  return even(w) + "×" + even(h);
}

function syncSettings() {
  $("seconds-out").textContent = formatSeconds(state.seconds);
  $("xfade-out").textContent = formatSeconds(state.xfade);
  $("length").textContent = state.shots.length ? formatSeconds(totalLength()) : "—";
  $("resolution").textContent = state.shots.length
    ? state.aspects.map(sizeFor).join(" · ")
    : "—";
  $("render").disabled = state.shots.length === 0 || Boolean(state.job && state.job.state === "running");
}

/* --- render -------------------------------------------------------------- */

async function startRender() {
  if (!state.shots.length) return;
  banner("");
  const form = new FormData();
  state.shots.forEach((shot) => form.append("images", shot.file, shot.file.name));
  form.append("settings", JSON.stringify({
    aspects: state.aspects,
    moves: state.shots.map((shot) => shot.move),
    seconds: state.seconds,
    xfade: state.xfade,
    height: state.height,
  }));

  setProgress(0, "Uploading to the local studio");
  $("progress-card").hidden = false;
  $("result").hidden = true;

  try {
    const response = await fetch("/api/render", { method: "POST", body: form });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "The render was refused");
    state.job = payload.job;
    pollJob(payload.job.id);
  } catch (error) {
    state.job = null;
    $("progress-card").hidden = true;
    banner(error.message);
    syncSettings();
  }
}

function setProgress(fraction, message) {
  const percent = Math.round(Math.max(0, Math.min(1, fraction)) * 100);
  $("bar-fill").style.width = percent + "%";
  $("progress-percent").textContent = percent + "%";
  $("progress-message").textContent = message || "";
}

function pollJob(jobId) {
  clearTimeout(state.poll);
  const tick = async () => {
    try {
      const response = await fetch("/api/job/" + encodeURIComponent(jobId));
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "Lost the job");
      const job = payload.job;
      state.job = job;
      setProgress(job.progress, job.message);
      if (job.state === "running" || job.state === "queued") {
        syncSettings();
        state.poll = setTimeout(tick, 400);
        return;
      }
      $("progress-card").hidden = true;
      syncSettings();
      if (job.state === "error") {
        banner(job.error || "The render stopped");
        return;
      }
      showOutputs(job.result.outputs || [], job.result.entry_id);
      loadLibrary();
    } catch (error) {
      $("progress-card").hidden = true;
      banner(error.message);
      syncSettings();
    }
  };
  tick();
}

function showOutputs(outputs, entryId) {
  if (!outputs.length) return;
  const first = outputs[0];
  const player = $("player");
  player.src = first.url;
  player.poster = first.poster_url;
  player.load();

  $("result-facts").textContent = [
    first.width + "×" + first.height,
    formatSeconds(first.duration),
    first.shots + (first.shots === 1 ? " shot" : " shots"),
    bytesLabel(first.bytes),
  ].join(" · ");

  const actions = $("result-actions");
  actions.innerHTML = "";
  outputs.forEach((output) => {
    const link = document.createElement("a");
    link.href = output.download;
    link.className = "primary-link";
    link.textContent = "Download " + output.aspect + " MP4";
    actions.appendChild(link);
  });
  if (entryId) {
    const again = document.createElement("button");
    again.type = "button";
    again.textContent = "Render again with these settings";
    again.addEventListener("click", () => renderAgain(entryId));
    actions.appendChild(again);
  }
  $("result").hidden = false;
  $("result").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function renderAgain(entryId) {
  banner("");
  try {
    const response = await fetch("/api/library/" + encodeURIComponent(entryId) + "/render", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        aspects: state.aspects,
        seconds: state.seconds,
        xfade: state.xfade,
        height: state.height,
      }),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "The render was refused");
    $("progress-card").hidden = false;
    setProgress(0, "Starting");
    pollJob(payload.job.id);
  } catch (error) {
    banner(error.message);
  }
}

/* --- library ------------------------------------------------------------- */

async function loadLibrary() {
  try {
    const response = await fetch("/api/library");
    const payload = await response.json();
    const entries = payload.entries || [];
    const strip = $("library-strip");
    strip.innerHTML = "";
    $("library").hidden = entries.length === 0;
    entries.slice(0, 12).forEach((entry) => {
      const output = (entry.outputs || [])[0];
      if (!output) return;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "library-item";
      const image = document.createElement("img");
      image.src = output.poster_url;
      image.alt = "";
      const label = document.createElement("span");
      label.textContent = output.aspect + " · " + formatSeconds(output.duration);
      button.append(image, label);
      button.addEventListener("click", () => {
        showOutputs(entry.outputs || [], entry.id);
      });
      strip.appendChild(button);
    });
  } catch (error) {
    /* the library is a convenience; a failure here must not block rendering */
  }
}

/* --- events -------------------------------------------------------------- */

function wireEvents() {
  const dropzone = $("dropzone");
  const input = $("file-input");
  dropzone.addEventListener("click", () => input.click());
  dropzone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      input.click();
    }
  });
  input.addEventListener("change", () => {
    addFiles(input.files);
    input.value = "";
  });
  ["dragenter", "dragover"].forEach((name) => dropzone.addEventListener(name, (event) => {
    event.preventDefault();
    dropzone.classList.add("hot");
  }));
  ["dragleave", "drop"].forEach((name) => dropzone.addEventListener(name, (event) => {
    event.preventDefault();
    dropzone.classList.remove("hot");
  }));
  dropzone.addEventListener("drop", (event) => addFiles(event.dataTransfer.files));

  $("seconds").addEventListener("input", (event) => {
    state.seconds = parseFloat(event.target.value);
    syncSettings();
  });
  $("xfade").addEventListener("input", (event) => {
    state.xfade = parseFloat(event.target.value);
    syncSettings();
  });
  $("render").addEventListener("click", startRender);
}

boot();
