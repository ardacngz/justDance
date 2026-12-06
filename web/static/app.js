// justDance local website: upload a song, trim it with the handles, start a render.
// Talks to web/server.py. No build step and no libraries.
"use strict";

const $ = (id) => document.getElementById(id);
const BODY_PARTS = ["Head", "Shoulders", "Left arm", "Right arm", "Hands", "Torso", "Hips", "Left leg", "Right leg"];
const MIN_FREE_SELECTION_S = 1;
// Longest clip the video can be made from (the server checks it too).
const MAX_SELECTION_S = 15;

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
  tickRender: null,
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
  state.end = Math.min(buffer.duration, MAX_SELECTION_S);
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
    if (snapOn()) selectFirstClip();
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
  $("stat-max").textContent = `of ${MAX_SELECTION_S} s max`;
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
    ? `Drag the handles to pick up to ${MAX_SELECTION_S} seconds. They snap to whole 8-counts.`
    : `Drag the handles to pick up to ${MAX_SELECTION_S} seconds. The video follows this part of the song.`;
}

// ---------- trimming ----------

function timeAt(clientX) {
  const rect = $("track").getBoundingClientRect();
  const frac = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
  return frac * state.duration;
}

// The longest selection from the start of the song, snapped if snapping is on.
function selectFirstClip() {
  if (snapOn()) {
    state.start = state.bounds[0].time;
    state.end = state.bounds[lastBoundWithin(0, 1)].time;
  } else {
    state.start = 0;
    state.end = Math.min(state.duration, MAX_SELECTION_S);
  }
}

// Furthest boundary index after `from` that keeps the selection within the limit
// (at least one 8-count, even if a single 8-count is longer than the limit).
function lastBoundWithin(from, dir) {
  let i = from + dir;
  while (state.bounds[i + dir] && Math.abs(state.bounds[i + dir].time - state.bounds[from].time) <= MAX_SELECTION_S + 0.01) i += dir;
  return Math.min(state.bounds.length - 1, Math.max(0, i));
}

// Move one edge. If it crosses the other edge, the selection slides along and
// keeps its length; if it gets longer than the limit, the other edge follows.
function setEdge(which, t) {
  if (snapOn()) {
    const last = state.bounds.length - 1;
    const i = nearestBoundIndex(t);
    let si = nearestBoundIndex(state.start), ei = nearestBoundIndex(state.end);
    const span = Math.max(1, ei - si);
    if (which === "start") {
      si = Math.min(i, last - 1);
      if (ei <= si) ei = Math.min(last, si + span);
      ei = Math.max(si + 1, Math.min(ei, lastBoundWithin(si, 1)));
    } else {
      ei = Math.max(i, 1);
      if (si >= ei) si = Math.max(0, ei - span);
      si = Math.min(ei - 1, Math.max(si, lastBoundWithin(ei, -1)));
    }
    state.start = state.bounds[si].time;
    state.end = state.bounds[ei].time;
  } else {
    const span = Math.max(MIN_FREE_SELECTION_S, state.end - state.start);
    if (which === "start") {
      state.start = Math.max(0, Math.min(t, state.duration - MIN_FREE_SELECTION_S));
      if (state.end < state.start + MIN_FREE_SELECTION_S) state.end = state.start + span;
      state.end = Math.min(state.duration, state.end, state.start + MAX_SELECTION_S);
    } else {
      state.end = Math.min(state.duration, Math.max(t, MIN_FREE_SELECTION_S));
      if (state.start > state.end - MIN_FREE_SELECTION_S) state.start = state.end - span;
      state.start = Math.max(0, state.start, state.end - MAX_SELECTION_S);
    }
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
  // Redraw every second so the elapsed times count up between polls.
  clearInterval(state.tickRender);
  state.tickRender = setInterval(() => state.render && drawProgress(), 1000);
}

function closeProgress() {
  state.view = "trim";
  clearInterval(state.pollRender);
  clearInterval(state.tickRender);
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

// How long a step may sit still before the page says so.
const STALL_MS = 2 * 60 * 1000;

const STATUS_LABEL = {
  done: "Done",
  running: "In progress",
  failed: "Failed",
  next: "Up next",
  queued: "Queued",
};

function since(ms) {
  const s = Math.max(0, Math.round(ms / 1000));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h ${m % 60} min`;
}

// The latest moment anything happened in this render: its creation, or a stage
// starting or finishing. Read from render.json, so it survives a page reload.
function lastActivity(r, song) {
  const times = [Date.parse(r.created_at)];
  const cs = song?.coach_status;
  if (cs?.updated_at) times.push(Date.parse(cs.updated_at));
  Object.values(r.stages || {}).forEach((s) => {
    ["started_at", "finished_at", "updated_at"].forEach((k) => s?.[k] && times.push(Date.parse(s[k])));
  });
  const valid = times.filter((t) => !Number.isNaN(t));
  return valid.length ? Math.max(...valid) : Date.now();
}

function progressSteps(r, song) {
  const n = r.trim.end_beat - r.trim.start_beat;
  const moves = Math.floor(n / 8);
  const stage = (key) => r.stages?.[key] || {};
  const st = (key) => stage(key).status || "waiting";
  return [
    { name: "Trim the song", doing: "Trimming the song", status: "done",
      detail: `${fmt(r.trim.start_s)} – ${fmt(r.trim.end_s)} · beats ${r.trim.start_beat}–${r.trim.end_beat}` },
    { name: "Analyse the beat", doing: "Analysing the beat", status: "done",
      detail: `${Math.round(state.analysis.bpm)} BPM · ${n} beats · ${plural(moves, "move")}` },
    coachStep(song),
    { name: "Write the routine", doing: "Writing the routine", status: st("routine"), error: stage("routine").error,
      detail: stage("routine").message || `Picking ${plural(moves, "move")} from the dictionary` },
    { name: "Generate the video", doing: "Generating the video", status: st("video"), error: stage("video").error,
      detail: clipDetail(r) },
    { name: "Assemble the video", doing: "Assembling the video", status: st("assembly"), error: stage("assembly").error,
      detail: stage("assembly").message || "Adding the song to the video" },
  ];
}

// The coach step, from coach_status.json (written by the coach stage as it works)
// and coach.png. A failed re-design keeps the coach that was already there.
function coachStep(song) {
  const cs = song.coach_status;
  const step = { name: "Design the coach", doing: "Designing the coach", detail: "An original dancer that fits the song" };
  if (cs?.status === "running") {
    return { ...step, status: "running", detail: cs.message || step.detail, fraction: cs.progress ?? 0 };
  }
  if (cs?.status === "failed" && !song.coach_url) {
    return { ...step, status: "failed", error: cs.error || cs.message };
  }
  if (song.coach_url) {
    const detail = cs?.status === "failed" ? `A new design failed (${cs.error}); keeping the current coach`
      : cs?.message && cs.message !== "Coach ready" ? cs.message : step.detail;
    return { ...step, status: "done", detail };
  }
  return { ...step, status: "waiting" };
}

function setText(id, text) {
  const el = $(id);
  if (el.textContent !== text) el.textContent = text;
}

function drawProgress() {
  const r = state.render;
  const song = state.song;
  const steps = progressSteps(r, song);
  const total = steps.length;
  const failedAt = steps.findIndex((s) => s.status === "failed");
  const current = failedAt >= 0 ? failedAt : steps.findIndex((s) => s.status !== "done");
  const doneCount = steps.filter((s) => s.status === "done").length;
  const idle = Date.now() - lastActivity(r, song);
  const stalled = current >= 0 && steps[current].status === "waiting" && idle > STALL_MS;

  // Overall bar: whole steps done, plus part of the current one.
  let partial = 0;
  if (current >= 0 && steps[current].status === "running") partial = steps[current].fraction ?? 0.5;
  const pct = Math.round(((doneCount + partial) / total) * 100);
  const bar = document.querySelector(".progress-bar");
  bar.setAttribute("aria-valuenow", String(pct));
  bar.classList.toggle("active", current >= 0 && steps[current].status === "running");
  bar.classList.toggle("failed", failedAt >= 0);
  $("progress-fill").style.width = `${Math.max(pct, 3)}%`;

  // Headline: what is happening right now, in words.
  const started = `started ${since(Date.now() - Date.parse(r.created_at))} ago`;
  if (failedAt >= 0) {
    setText("progress-title", `${steps[failedAt].name} failed`);
    setText("progress-sub", r.error || steps[failedAt].error || "See the stage's log for details.");
  } else if (current < 0) {
    setText("progress-title", "Your video is ready");
    setText("progress-sub", `All ${total} steps done`);
  } else if (steps[current].status === "running") {
    setText("progress-title", `${steps[current].doing}…`);
    setText("progress-sub", `Step ${current + 1} of ${total} · ${started}`);
  } else {
    setText("progress-title", `Up next: ${steps[current].name}`);
    setText("progress-sub", `Step ${current + 1} of ${total} · ${doneCount} done · waiting ${since(idle)}`);
  }

  const list = $("steps");
  list.innerHTML = "";
  steps.forEach((s, i) => {
    const kind = s.status === "waiting" ? (i === current ? "next" : "queued") : s.status;
    const li = document.createElement("li");
    li.className = `step ${kind}`;
    const mark = kind === "done" ? "✓" : kind === "failed" ? "!" : kind === "running" ? "" : String(i + 1);
    li.innerHTML = `<span class="mark">${mark}</span>
      <span class="body"><span class="name"></span><span class="detail"></span></span>
      <span class="pill"></span>`;
    li.querySelector(".name").textContent = s.name;
    li.querySelector(".detail").textContent = kind === "failed" && s.error ? s.error : s.detail;
    li.querySelector(".pill").textContent = STATUS_LABEL[kind];
    if (kind === "running" && s.fraction != null) {
      const mini = document.createElement("span");
      mini.className = "mini-bar";
      mini.innerHTML = "<span></span>";
      mini.firstChild.style.width = `${Math.round(s.fraction * 100)}%`;
      li.querySelector(".body").appendChild(mini);
    }
    if (i === current && stalled) {
      const note = document.createElement("span");
      note.className = "note";
      note.textContent = `No progress for ${since(idle)}. This step may not be connected to the website yet; the page keeps checking.`;
      li.querySelector(".body").appendChild(note);
    }
    list.appendChild(li);
  });

  $("preview-status").textContent = failedAt >= 0 ? "Generation failed"
    : current < 0 ? "Video ready"
    : `Generating · step ${current + 1} of ${total}`;

  // Show the coach; a new design gets a new URL so the browser does not keep the old image.
  const coach = $("coach-box");
  if (song.coach_url) {
    const src = `${song.coach_url}?v=${encodeURIComponent(song.coach_status?.finished_at || "")}`;
    let img = coach.querySelector("img");
    if (!img) {
      coach.innerHTML = "";
      img = document.createElement("img");
      img.alt = "The coach for this song";
      coach.appendChild(img);
    }
    if (img.getAttribute("src") !== src) img.src = src;
  } else if (song.coach_status?.status === "running" && !coach.querySelector(".coach-wait")) {
    coach.innerHTML = '<div class="coach-wait"><span class="spinner"></span><span>Designing the coach…</span></div>';
  }

  if (r.stages?.assembly?.status === "done") {
    clearInterval(state.pollRender);
    clearInterval(state.tickRender);
    $("stage-progress").hidden = true;
    const video = $("stage-video");
    video.src = r.video_url;
    video.hidden = false;
    $("preview-status").textContent = "Video ready";
    state.view = "video";
    updateStats();
  }
}

// The video stage makes one video of the whole routine on fal (justdance/video).
function clipDetail(r) {
  const v = r.stages?.video || {};
  const cost = v.fal_cost_usd != null ? ` · about $${Number(v.fal_cost_usd).toFixed(2)}` : "";
  if (v.status === "done") return `${v.message || "Video made"}${cost}`;
  if (v.status === "running" && v.message) return v.message;
  return "The coach dances the routine (one fal video, a few minutes)";
}

// ---------- recent runs ----------

const TRASH_ICON = '<svg aria-hidden="true" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v5M14 11v5"/></svg>';

async function refreshRecent() {
  let songs = [];
  try { songs = await api("/api/songs"); } catch (_) { return; }
  const box = $("recent");
  box.innerHTML = "";
  if (!songs.length) {
    box.innerHTML = '<div class="muted small">No songs yet</div>';
    return;
  }
  songs.forEach((s) => box.appendChild(recentRow(s)));
}

function recentRow(s) {
  const row = document.createElement("div");
  row.className = "run-row";

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "run" + (state.song && state.song.song_id === s.song_id ? " current" : "");
  const a = s.analysis?.status || "waiting";
  const renders = s.renders || [];
  const ready = renders.filter((r) => r.stages?.assembly?.status === "done").length;
  const coachBusy = s.coach_status?.status === "running";
  const meta = a === "failed" ? "analysis failed"
    : a !== "done" ? "analysing the beat…"
    : coachBusy ? "designing the coach…"
    : renders.length ? `${renders.length} trim${renders.length > 1 ? "s" : ""}${ready ? ` · ${ready} video${ready > 1 ? "s" : ""} ready` : ""}`
    : "ready to trim";
  const dot = a === "failed" ? "failed" : a !== "done" || coachBusy ? "running" : ready ? "done" : "";
  btn.innerHTML = `<span class="dot ${dot}"></span><span class="text"><span class="name"></span><span class="meta"></span></span>`;
  btn.querySelector(".name").textContent = s.name;
  btn.querySelector(".meta").textContent = meta;
  btn.addEventListener("click", () => openSong(s.song_id));

  const del = document.createElement("button");
  del.type = "button";
  del.className = "run-delete";
  del.innerHTML = TRASH_ICON;
  del.title = "Delete this song";
  del.setAttribute("aria-label", `Delete ${s.name}`);
  del.addEventListener("click", () => askDelete(row, s));

  row.append(btn, del);
  return row;
}

// Ask in the row itself, so the user sees exactly which song goes.
function askDelete(row, s) {
  const n = (s.renders || []).length;
  row.className = "run-row confirm";
  row.innerHTML = `<div class="confirm-text"><span class="strong"></span>
      <span class="meta">Removes the song, its analysis${n ? `, ${n} trim${n > 1 ? "s" : ""}` : ""} and any coach or clips. This can't be undone.</span></div>
    <div class="confirm-actions">
      <button type="button" class="btn-danger">Delete</button>
      <button type="button" class="btn-ghost">Cancel</button>
    </div>
    <div class="confirm-error" role="alert"></div>`;
  row.querySelector(".strong").textContent = `Delete “${s.name}”?`;
  const [yes, no] = row.querySelectorAll("button");
  no.addEventListener("click", refreshRecent);
  yes.addEventListener("click", async () => {
    yes.disabled = no.disabled = true;
    yes.textContent = "Deleting…";
    try {
      await api(`/api/songs/${s.song_id}`, { method: "DELETE" });
    } catch (e) {
      row.querySelector(".confirm-error").textContent = `Could not delete: ${e.message}`;
      yes.disabled = no.disabled = false;
      yes.textContent = "Delete";
      return;
    }
    if (state.song && state.song.song_id === s.song_id) clearSong();
    refreshRecent();
  });
  no.focus();
}

// Back to the empty page, as before any song was opened.
function clearSong() {
  stopPlayback();
  closeProgress();
  clearInterval(state.pollSong);
  Object.assign(state, { song: null, audioBuffer: null, duration: 0, analysis: null, bounds: [], start: 0, end: 0, render: null });
  audio.removeAttribute("src");
  audio.load();
  $("dropzone").hidden = false;
  $("song-card").hidden = true;
  $("replace-btn").hidden = true;
  $("track-empty").hidden = false;
  ["frame", "dim-left", "dim-right", "playhead"].forEach((id) => { $(id).hidden = true; });
  $("play-btn").disabled = true;
  $("reset-btn").disabled = true;
  $("time-now").textContent = $("time-total").textContent = fmt(0);
  $("stage-hint").textContent = "Start by uploading a song on the left";
  drawTicks();
  drawWave();
  updateStats();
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
    selectFirstClip();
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
