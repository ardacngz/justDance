// justDance local website: upload a song, trim it with the handles, start a render.
// Talks to web/server.py. No build step and no libraries.
"use strict";

const $ = (id) => document.getElementById(id);
const BODY_PARTS = ["Head", "Shoulders", "Left arm", "Right arm", "Hands", "Torso", "Hips", "Left leg", "Right leg"];
const MIN_FREE_SELECTION_S = 1;

const state = {
  song: null,          // song from the server
  audioBuffer: null,   // decoded audio, for the waveform
  duration: 0,
  analysis: null,      // summary of analysis.json (tempo, beats, counts8)
  bounds: [],          // 8-count boundaries [{time, beat}] for snapping
  start: 0,            // selection, in seconds
  end: 0,
  render: null,
  view: "trim",        // "trim", "progress" or "video"
  pollSong: null,
  pollRender: null,
  playing: false,
};

const audio = $("audio");
let audioCtx = null;

// ---------- helpers ----------

function fmt(t) {
  if (!isFinite(t)) return "–";
  const m = Math.floor(t / 60);
  const s = t - m * 60;
  return `${m}:${s.toFixed(1).padStart(4, "0")}`;
}

function fmtShort(t) {
  const m = Math.floor(t / 60);
  return `${m}:${String(Math.floor(t - m * 60)).padStart(2, "0")}`;
}

function plural(n, word) {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

function fmtSize(bytes) {
  return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.round(bytes / 1024)} KB`;
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `${res.status} ${res.statusText}`);
  return data;
}

async function decode(arrayBuffer) {
  audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
  return audioCtx.decodeAudioData(arrayBuffer);
}

function snapOn() {
  return $("snap").checked && state.bounds.length > 1;
}

function nearestBoundIndex(t) {
  let best = 0;
  state.bounds.forEach((b, i) => {
    if (Math.abs(b.time - t) < Math.abs(state.bounds[best].time - t)) best = i;
  });
  return best;
}

function nearestBeat(t) {
  const beats = state.analysis.beats;
  let best = 0;
  beats.forEach((b, i) => { if (Math.abs(b - t) < Math.abs(beats[best] - t)) best = i; });
  return best;
}

function selectionBeats() {
  if (!state.analysis) return null;
  const n = state.analysis.beats.length;
  if (snapOn()) {
    return { start: state.bounds[nearestBoundIndex(state.start)].beat, end: state.bounds[nearestBoundIndex(state.end)].beat };
  }
  const start = nearestBeat(state.start);
  const endTime = state.end >= state.analysis.grid_end_time ? Infinity : state.end;
  const end = endTime === Infinity ? n : Math.max(start + 1, nearestBeat(endTime));
  return { start, end };
}

// ---------- song loading ----------

async function uploadFile(file) {
  if (!file) return;
  if (!/\.mp3$/i.test(file.name)) {
    $("upload-status").textContent = "Please choose an MP3 file.";
    return;
  }
  stopPlayback();
  closeProgress();
  $("upload-status").textContent = `Uploading ${file.name}…`;
  try {
    const [song, buffer] = await Promise.all([
      api(`/api/songs?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file }),
      file.arrayBuffer().then(decode),
    ]);
    audio.src = URL.createObjectURL(file);
    setSong(song, buffer, file.size);
    $("upload-status").textContent = "";
    refreshRecent();
  } catch (e) {
    $("upload-status").textContent = `Could not load the song: ${e.message}`;
  }
}

async function openSong(songId) {
  stopPlayback();
  closeProgress();
  $("upload-status").textContent = "Opening…";
  try {
    const song = await api(`/api/songs/${songId}`);
    const res = await fetch(song.source_url);
    const bytes = await res.arrayBuffer();
    const buffer = await decode(bytes.slice(0));
    audio.src = song.source_url;
    setSong(song, buffer, bytes.byteLength);
    $("upload-status").textContent = "";
    refreshRecent();
  } catch (e) {
    $("upload-status").textContent = `Could not open the song: ${e.message}`;
  }
}

function setSong(song, buffer, size) {
  state.song = song;
  state.audioBuffer = buffer;
  state.duration = buffer.duration;
  state.start = 0;
  state.end = buffer.duration;
  state.render = null;
  setAnalysis(song.analysis_summary);

  $("dropzone").hidden = true;
  $("song-card").hidden = false;
  $("replace-btn").hidden = false;
  $("song-name").textContent = song.name;
  $("song-meta").textContent = `${fmtShort(buffer.duration)} · MP3 · ${fmtSize(size)}`;
  $("track-empty").hidden = true;
  ["frame", "dim-left", "dim-right", "playhead"].forEach((id) => { $(id).hidden = false; });
  $("play-btn").disabled = false;
  $("reset-btn").disabled = false;
  $("time-total").textContent = fmt(buffer.duration);
  $("stage-hint").textContent = "Trim the song below, then press Generate";

  drawTicks();
  layout();
  watchAnalysis();
}

function setAnalysis(summary) {
  state.analysis = summary || null;
  state.bounds = [];
  if (state.analysis) {
    const c8 = state.analysis.counts8.filter((c) => !c.is_pickup);
    state.bounds = c8.map((c) => ({ time: c.start_time, beat: c.start_beat }));
    const last = c8[c8.length - 1];
    if (last) state.bounds.push({ time: last.end_time, beat: last.end_beat });
    if (snapOn()) {
      state.start = state.bounds[0].time;
      state.end = state.bounds[state.bounds.length - 1].time;
    }
  }
  updateStats();
}

function watchAnalysis() {
  clearInterval(state.pollSong);
  const check = async () => {
    if (!state.song) return;
    const status = state.song.analysis?.status;
    if (status === "done" && state.analysis) return clearInterval(state.pollSong);
    if (status === "failed") return clearInterval(state.pollSong);
    try {
      const song = await api(`/api/songs/${state.song.song_id}`);
      if (song.song_id !== state.song.song_id) return;
      state.song = song;
      if (song.analysis_summary && !state.analysis) {
        setAnalysis(song.analysis_summary);
        layout();
        refreshRecent();
      } else {
        updateStats();
      }
    } catch (_) { /* keep trying */ }
  };
  check();
  state.pollSong = setInterval(check, 2000);
}

// ---------- trimmer drawing ----------

function drawWave() {
  const canvas = $("wave");
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(rect.width * dpr);
  canvas.height = Math.round(rect.height * dpr);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, rect.width, rect.height);
  if (!state.audioBuffer) return;

  const barW = 3, gap = 2, pad = 6;
  const n = Math.max(1, Math.floor((rect.width - pad * 2) / (barW + gap)));
  const data = state.audioBuffer.getChannelData(0);
  const per = Math.floor(data.length / n) || 1;
  const peaks = new Float32Array(n);
  let max = 0;
  for (let i = 0; i < n; i++) {
    let sum = 0;
    const from = i * per, to = Math.min(data.length, from + per);
    for (let j = from; j < to; j += 16) sum += data[j] * data[j];
    peaks[i] = Math.sqrt(sum / Math.max(1, (to - from) / 16));
    max = Math.max(max, peaks[i]);
  }
  const s = state.start / state.duration, e = state.end / state.duration;
  for (let i = 0; i < n; i++) {
    const h = Math.max(4, (peaks[i] / (max || 1)) * (rect.height - 16));
    const x = pad + i * (barW + gap);
    const frac = (i + 0.5) / n;
    ctx.fillStyle = frac >= s && frac <= e ? "#A58FE8" : "#DAD4E8";
    ctx.beginPath();
    ctx.roundRect ? ctx.roundRect(x, (rect.height - h) / 2, barW, h, 1.5) : ctx.rect(x, (rect.height - h) / 2, barW, h);
    ctx.fill();
  }
}

function drawTicks() {
  const box = $("ticks");
  box.innerHTML = "";
  if (!state.duration) return;
  const step = [5, 10, 15, 30, 60, 120, 300].find((s) => state.duration / s <= 8) || 600;
  for (let t = 0; t < state.duration - step * 0.3; t += step) {
    const span = document.createElement("span");
    span.style.left = `${(t / state.duration) * 100}%`;
    span.textContent = fmtShort(t);
    box.appendChild(span);
  }
}

function layout() {
  if (!state.duration) return;
  const s = (state.start / state.duration) * 100;
  const e = (state.end / state.duration) * 100;
  $("frame").style.left = `${s}%`;
  $("frame").style.right = `${100 - e}%`;
  $("dim-left").style.width = `${s}%`;
  $("dim-right").style.width = `${100 - e}%`;
  drawWave();
  movePlayhead();
  updateStats();
}

function movePlayhead() {
  const t = audio.currentTime || state.start;
  $("playhead").style.left = state.duration ? `${(t / state.duration) * 100}%` : "0%";
  $("time-now").textContent = fmt(t);
}

function updateStats() {
  const has = !!state.duration;
  $("stat-start").textContent = has ? fmt(state.start) : "–";
  $("stat-end").textContent = has ? fmt(state.end) : "–";
  $("stat-length").textContent = has ? `${(state.end - state.start).toFixed(1)} s` : "–";
  $("sel-range").textContent = has ? `${fmt(state.start)} – ${fmt(state.end)}` : "–";

  const note = $("analysis-note");
  const status = state.song?.analysis?.status;
  const beats = selectionBeats();
  if (state.analysis && beats) {
    const n = beats.end - beats.start;
    $("fact-bpm").textContent = `${Math.round(state.analysis.bpm)} BPM`;
    $("fact-beats").textContent = n;
    $("fact-moves").textContent = Math.floor(n / 8);
    note.textContent = "From the song analysis. Updates when you move the handles.";
  } else {
    $("fact-bpm").textContent = $("fact-beats").textContent = $("fact-moves").textContent = "–";
    note.textContent = !state.song ? "Upload a song to choose a clip"
      : status === "failed" ? `The beat analysis failed: ${state.song.analysis.error || "see analysis.log"}`
      : "Analysing the beat…";
  }

  const ready = !!(state.analysis && beats && beats.end > beats.start);
  const gen = $("generate-btn");
  if (!gen.classList.contains("cancel")) {
    gen.disabled = !ready;
    $("generate-note").textContent = ready ? "Runs locally. No account needed."
      : state.song ? "Generate turns on when the beat analysis is done." : "Runs locally. No account needed.";
  }
  $("snap").disabled = !state.analysis;
  $("trim-hint").textContent = state.view === "progress" ? "The trim is locked while the video is generating."
    : state.view === "video" ? "Video ready. Press \u201cBack to trimming\u201d to try another part."
    : snapOn()
    ? "Drag the handles to trim. They snap to whole 8-counts."
    : "Drag the handles to trim. The video follows this part of the song.";
}

// ---------- trimming ----------

function timeAt(clientX) {
  const rect = $("track").getBoundingClientRect();
  const frac = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
  return frac * state.duration;
}

function setEdge(which, t) {
  if (snapOn()) {
    const i = nearestBoundIndex(t);
    const si = nearestBoundIndex(state.start), ei = nearestBoundIndex(state.end);
    if (which === "start") state.start = state.bounds[Math.min(i, ei - 1)].time;
    else state.end = state.bounds[Math.max(i, si + 1)].time;
  } else if (which === "start") {
    state.start = Math.max(0, Math.min(t, state.end - MIN_FREE_SELECTION_S));
  } else {
    state.end = Math.min(state.duration, Math.max(t, state.start + MIN_FREE_SELECTION_S));
  }
  layout();
}

function stepEdge(which, dir, big) {
  if (snapOn()) {
    const i = nearestBoundIndex(which === "start" ? state.start : state.end) + dir * (big ? 4 : 1);
    const clamped = Math.min(state.bounds.length - 1, Math.max(0, i));
    setEdge(which, state.bounds[clamped].time);
  } else {
    setEdge(which, (which === "start" ? state.start : state.end) + dir * (big ? 5 : 0.5));
  }
}

function bindHandle(el, which) {
  el.addEventListener("pointerdown", (ev) => {
    if (trimLocked()) return;
    ev.preventDefault();
    el.setPointerCapture(ev.pointerId);
    const move = (e) => setEdge(which, timeAt(e.clientX));
    const up = () => {
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
    };
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
  });
  el.addEventListener("keydown", (ev) => {
    if (trimLocked()) return;
    if (ev.key === "ArrowLeft" || ev.key === "ArrowRight") {
      ev.preventDefault();
      stepEdge(which, ev.key === "ArrowLeft" ? -1 : 1, ev.shiftKey);
    }
  });
}

function trimLocked() {
  return !state.duration || state.view !== "trim";
}

// ---------- playback ----------

function stopPlayback() {
  audio.pause();
  state.playing = false;
  setPlayIcon(false);
}

function setPlayIcon(playing) {
  $("play-icon").innerHTML = playing ? '<path d="M6 4h4v16H6zM14 4h4v16h-4z"/>' : '<path d="M7 4v16l13-8z"/>';
  $("play-btn").setAttribute("aria-label", playing ? "Pause" : "Play selection");
}

function tick() {
  if (!state.playing) return;
  if (audio.currentTime >= state.end) {
    stopPlayback();
    audio.currentTime = state.start;
  }
  movePlayhead();
  requestAnimationFrame(tick);
}

async function togglePlay() {
  if (state.playing) return stopPlayback();
  if (audio.currentTime < state.start || audio.currentTime >= state.end - 0.05) audio.currentTime = state.start;
  try {
    await audio.play();
    state.playing = true;
    setPlayIcon(true);
    requestAnimationFrame(tick);
  } catch (e) {
    $("upload-status").textContent = `Could not play: ${e.message}`;
  }
}

// ---------- rendering ----------

async function generate() {
  if ($("generate-btn").classList.contains("cancel")) return closeProgress();
  const beats = selectionBeats();
  if (!beats) return;
  stopPlayback();
  try {
    state.render = await api(`/api/songs/${state.song.song_id}/renders`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ start_beat: beats.start, end_beat: beats.end }),
    });
  } catch (e) {
    $("generate-note").textContent = `Could not start: ${e.message}`;
    return;
  }
  openProgress();
  refreshRecent();
}

function openProgress() {
  state.view = "progress";
  $("stage-empty").hidden = true;
  $("stage-video").hidden = true;
  $("stage-progress").hidden = false;
  const btn = $("generate-btn");
  btn.classList.add("cancel");
  btn.disabled = false;
  btn.textContent = "Back to trimming";
  $("generate-note").textContent = "The render keeps its files in runs/ if you go back.";
  updateStats();
  drawProgress();
  clearInterval(state.pollRender);
  state.pollRender = setInterval(pollRender, 3000);
}

function closeProgress() {
  state.view = "trim";
  clearInterval(state.pollRender);
  $("stage-progress").hidden = true;
  $("stage-video").hidden = true;
  $("stage-empty").hidden = false;
  $("preview-status").textContent = "Not generated yet";
  const btn = $("generate-btn");
  btn.classList.remove("cancel");
  btn.textContent = "Generate dance video";
  updateStats();
}

async function pollRender() {
  if (!state.render || !state.song) return;
  try {
    const [render, song] = await Promise.all([
      api(`/api/songs/${state.song.song_id}/renders/${state.render.render_id}`),
      api(`/api/songs/${state.song.song_id}`),
    ]);
    state.render = render;
    state.song = song;
    drawProgress();
  } catch (_) { /* keep trying */ }
}

function drawProgress() {
  const r = state.render;
  const song = state.song;
  const n = r.trim.end_beat - r.trim.start_beat;
  const st = (key) => r.stages?.[key]?.status || "waiting";
  const steps = [
    { name: "Trim the song", detail: `${fmt(r.trim.start_s)} – ${fmt(r.trim.end_s)} · beats ${r.trim.start_beat}–${r.trim.end_beat}`, status: "done" },
    { name: "Analyse the beat", detail: `${Math.round(state.analysis.bpm)} BPM · ${n} beats · ${plural(Math.floor(n / 8), "move")} → analysis.json`, status: "done" },
    { name: "Design the coach", detail: "coach.png · character.json", status: song.coach_url ? "done" : "waiting" },
    { name: "Write the routine", detail: `Picking ${plural(Math.floor(n / 8), "move")} from the dictionary → routine.json`, status: st("routine") },
    { name: "Generate the clips", detail: clipDetail(r, Math.floor(n / 8)), status: st("video") },
    { name: "Assemble the video", detail: "Clips + song → just_dance.mp4", status: st("assembly") },
  ];
  const list = $("steps");
  list.innerHTML = "";
  steps.forEach((s, i) => {
    const li = document.createElement("li");
    li.className = `step ${s.status}`;
    li.innerHTML = `<span class="mark">${s.status === "done" ? "✓" : s.status === "failed" ? "!" : i + 1}</span>
      <span class="body"><span class="name"></span><span class="detail"></span></span>
      <span class="status"></span>`;
    li.querySelector(".name").textContent = s.name;
    li.querySelector(".detail").textContent = s.detail;
    li.querySelector(".status").textContent = s.status;
    list.appendChild(li);
  });
  const doneCount = steps.filter((s) => s.status === "done").length;
  $("preview-status").textContent = r.error ? `Failed: ${r.error}` : `Generating · step ${Math.min(doneCount + 1, 6)} of 6`;

  const coach = $("coach-box");
  if (song.coach_url && !coach.querySelector("img")) {
    coach.innerHTML = "";
    const img = document.createElement("img");
    img.src = song.coach_url;
    img.alt = "The coach for this song";
    coach.appendChild(img);
  }

  if (st("assembly") === "done") {
    clearInterval(state.pollRender);
    $("stage-progress").hidden = true;
    const video = $("stage-video");
    video.src = r.video_url;
    video.hidden = false;
    $("preview-status").textContent = "Video ready";
    state.view = "video";
    updateStats();
  }
}

function clipDetail(r, total) {
  const v = r.stages?.video || {};
  const done = v.done ?? 0;
  const cost = v.fal_cost_usd != null ? ` · $${Number(v.fal_cost_usd).toFixed(2)}` : "";
  return `${done} of ${plural(v.total ?? total, "clip")} → clips/${cost}`;
}

// ---------- recent runs ----------

async function refreshRecent() {
  let songs = [];
  try { songs = await api("/api/songs"); } catch (_) { return; }
  const box = $("recent");
  box.innerHTML = "";
  if (!songs.length) {
    box.innerHTML = '<div class="muted small">No songs yet</div>';
    return;
  }
  songs.slice(0, 8).forEach((s) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "run" + (state.song && state.song.song_id === s.song_id ? " current" : "");
    const a = s.analysis?.status || "waiting";
    const renders = s.renders || [];
    const ready = renders.filter((r) => r.stages?.assembly?.status === "done").length;
    const meta = a === "failed" ? "analysis failed"
      : a !== "done" ? "analysing the beat…"
      : renders.length ? `${renders.length} trim${renders.length > 1 ? "s" : ""}${ready ? ` · ${ready} video${ready > 1 ? "s" : ""} ready` : ""}`
      : "ready to trim";
    const dot = a === "failed" ? "failed" : a !== "done" ? "running" : ready ? "done" : "";
    btn.innerHTML = `<span class="dot ${dot}"></span><span class="text"><span class="name"></span><span class="meta"></span></span>`;
    btn.querySelector(".name").textContent = s.name;
    btn.querySelector(".meta").textContent = meta;
    btn.addEventListener("click", () => openSong(s.song_id));
    box.appendChild(btn);
  });
}

// ---------- wiring ----------

function init() {
  const chips = $("chips");
  BODY_PARTS.forEach((p) => {
    const b = document.createElement("button");
    b.type = "button";
    b.disabled = true;
    b.textContent = p;
    chips.appendChild(b);
  });

  const input = $("file-input");
  input.addEventListener("change", () => uploadFile(input.files[0]));
  $("replace-btn").addEventListener("click", () => { input.value = ""; input.click(); });

  const drop = $("dropzone");
  ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => uploadFile(e.dataTransfer.files[0]));
  // Dropping anywhere on the sidebar also works once a song is loaded.
  document.querySelector(".sidebar").addEventListener("dragover", (e) => e.preventDefault());
  document.querySelector(".sidebar").addEventListener("drop", (e) => {
    e.preventDefault();
    if (e.dataTransfer.files[0]) uploadFile(e.dataTransfer.files[0]);
  });

  bindHandle($("handle-start"), "start");
  bindHandle($("handle-end"), "end");
  $("track").addEventListener("pointerdown", (e) => {
    if (!state.duration || e.target.closest(".handle")) return;
    const t = timeAt(e.clientX);
    audio.currentTime = Math.min(Math.max(t, state.start), state.end);
    movePlayhead();
  });

  $("play-btn").addEventListener("click", togglePlay);
  $("reset-btn").addEventListener("click", () => {
    if (trimLocked()) return;
    if (snapOn()) {
      state.start = state.bounds[0].time;
      state.end = state.bounds[state.bounds.length - 1].time;
    } else {
      state.start = 0;
      state.end = state.duration;
    }
    audio.currentTime = state.start;
    layout();
  });
  $("snap").addEventListener("change", () => {
    if (snapOn()) {
      setEdge("start", state.start);
      setEdge("end", state.end);
    }
    updateStats();
  });
  $("generate-btn").addEventListener("click", generate);
  audio.addEventListener("ended", stopPlayback);
  window.addEventListener("resize", () => { if (state.duration) layout(); });

  updateStats();
  refreshRecent();
}

init();
