// Hermes Smart Bridge — Cloudflare Worker
// Holds the Telegram webhook while the GitHub Actions session is asleep.
// On a message from the allowed chat: wakes Hermes via repository_dispatch,
// then deletes the webhook so the gateway's own polling takes over.
// The scheduled() watchdog re-arms the webhook whenever no run is active.

// 2026-12-06: this file must never cancel a hermes.yml run again. On 2026-12-06 it
// cancelled a live session at 01:30Z and the bot was dark for 4.5 hours, silently. The
// watchdog only ever ADDS now: it keeps the webhook armed for the cold-start path and it
// starts a session when none is active. Both are idempotent and cannot kill anything.

// 2026-12-13: the clock moved here because GitHub honors almost none of this repo's
// schedules (session_chain.yml on cron */5 has zero scheduled fires in 12 hours;
// watchdog.yml on */15 fires once or twice a day). Cloudflare does fire this cron. So the
// tick below is the clock: it decides, and when a run looks wedged it asks
// session_chain.yml to run by workflow_dispatch instead of cancelling anything itself.
// The 2026-12-06 rule stands: this file still never cancels a hermes.yml run. The cancel
// authority stays in session_chain.yml, which only cancels a run whose gateway step has
// already completed and sat past five minutes.
import { buildMessages, afterFastAnswer, needsWork, deniesMemory, safeUnprovenLine, systemPromptFor } from "./answer_first.mjs";
import {
  classifyAction, parseWhen, reminderBody, reminderConfirm, noteConfirm, stateAnswer, splitDue,
  remindersList, notesList, pickCancel, cancelDone, cancelAmbiguous, cancelNone,
  EDGE_TOOLS_VERSION
} from "./edge_tools.mjs";

const VAULT_API = "https://api.github.com/repos/ysrg2003/hermes-agent-vault/contents/";
const OUTAGE_PATH = ".hermes-memory/watchdog/worker-state.json";

async function vaultPaused(ghHeaders) {
  try {
    const r = await fetch(VAULT_API + ".hermes-memory/PAUSED", { headers: ghHeaders });
    return r.ok;
  } catch (e) {
    return false;
  }
}

async function readOutage(ghHeaders) {
  try {
    const r = await fetch(VAULT_API + OUTAGE_PATH, { headers: ghHeaders, cache: "no-store" });
    if (!r.ok) return { state: {}, sha: null, ok: false };
    const j = await r.json();
    const txt = atob((j.content || "").replace(/\n/g, ""));
    return { state: JSON.parse(txt || "{}"), sha: j.sha, ok: true };
  } catch (e) {
    return { state: {}, sha: null, ok: false };
  }
}

async function writeOutage(ghHeaders, state, sha) {
  try {
    const body = { message: "watchdog: outage state", content: btoa(JSON.stringify(state)) };
    if (sha) body.sha = sha;
    await fetch(VAULT_API + OUTAGE_PATH, { method: "PUT", headers: ghHeaders, body: JSON.stringify(body) });
  } catch (e) { /* state is best effort, never a reason to skip the dispatch */ }
}

// Wedged-session escalation. Nudging session_chain every tick is the recovery attempt;
// this is the record for whoever reads the vault next when the recovery is not working.
// Stateless on purpose: "three consecutive ticks" is just the wedged run having sat more
// than 15 minutes past its gateway step, which is exactly three five-minute ticks, so no
// extra state has to survive between invocations.
const ESCALATE_PATH = ".hermes-memory/session-logs/escalations.log";

async function appendEscalation(ghHeaders, line) {
  try {
    const r = await fetch(VAULT_API + ESCALATE_PATH, { headers: ghHeaders });
    let prev = "", sha = null;
    if (r.ok) {
      const j = await r.json();
      prev = fromB64(j.content);
      sha = j.sha;
    }
    const kept = prev.split("\n").filter(Boolean).slice(-199).join("\n");
    const body = {
      message: "watchdog: wedged session escalation",
      content: toB64((kept ? kept + "\n" : "") + line + "\n")
    };
    if (sha) body.sha = sha;
    const w = await fetch(VAULT_API + ESCALATE_PATH, { method: "PUT", headers: ghHeaders, body: JSON.stringify(body) });
    return w.ok;
  } catch (e) {
    return false;
  }
}

// --- pending-message ledger -------------------------------------------------
// A message delivered to this webhook is consumed: if the thin run never starts,
// or starts and dies before it answers, nothing would ever retry it. So every
// thin dispatch leaves a record in the private vault, and the five-minute cron
// hands anything unclaimed (or claimed but never answered) to the full session.
// One answer only: the thin job claims the entry as its first act, and marks it
// answered immediately before it sends, so a fallback never speaks over a reply
// that already went out.
const PENDING_DIR = ".hermes-memory/pending/";

function toB64(text) {
  const bytes = new TextEncoder().encode(text);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}

function fromB64(b64) {
  const bin = atob((b64 || "").replace(/\n/g, ""));
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new TextDecoder().decode(bytes);
}

function pendingPath(chatId, messageId) {
  return PENDING_DIR + chatId + "_" + messageId + ".json";
}

async function writePending(ghHeaders, chatId, messageId, text) {
  const entry = { chat_id: chatId, message_id: messageId, text: text, state: "pending", at: new Date().toISOString() };
  try {
    const r = await fetch(VAULT_API + pendingPath(chatId, messageId), {
      method: "PUT", headers: ghHeaders,
      body: JSON.stringify({ message: "pending message " + messageId, content: toB64(JSON.stringify(entry)) })
    });
    return r.ok;
  } catch (e) {
    return false;
  }
}

async function readPending(ghHeaders, path) {
  try {
    const r = await fetch(VAULT_API + path, { headers: ghHeaders });
    if (!r.ok) return { entry: null, sha: null };
    const j = await r.json();
    return { entry: JSON.parse(fromB64(j.content) || "{}"), sha: j.sha };
  } catch (e) {
    return { entry: null, sha: null };
  }
}

async function deletePending(ghHeaders, path, sha) {
  try {
    await fetch(VAULT_API + path, {
      method: "DELETE", headers: ghHeaders,
      body: JSON.stringify({ message: "ledger: clear " + path, sha: sha })
    });
    return true;
  } catch (e) {
    return false;
  }
}

async function ledgerSweep(ghRepoApi, ghHeaders, timeoutMin) {
  let items = [];
  try {
    const r = await fetch(VAULT_API + PENDING_DIR, { headers: ghHeaders });
    if (!r.ok) return;
    const j = await r.json();
    if (Array.isArray(j)) items = j.filter(x => x.type === "file" && x.name.endsWith(".json"));
  } catch (e) {
    return;
  }
  for (const item of items) {
    const path = PENDING_DIR + item.name;
    const { entry, sha } = await readPending(ghHeaders, path);
    if (!entry || !entry.at) { await deletePending(ghHeaders, path, sha); continue; }
    const ageMin = (Date.now() - Date.parse(entry.at)) / 60000;
    if (entry.state === "answered") { await deletePending(ghHeaders, path, sha); continue; }
    if (ageMin < timeoutMin) continue;
    const ok = await dispatchSession(ghRepoApi, ghHeaders, entry.text || "", "ledger_fallback");
    await deletePending(ghHeaders, path, sha);
    console.log("ledger_fallback message=" + entry.message_id + " state=" + entry.state + " age_min=" + ageMin.toFixed(1) + " dispatched=" + ok);
  }
}

// A voice note or a photo arriving while the bot is dark used to be dispatched with the
// placeholder "(رسالة صوتية أو مرفق)" and nothing else, so the woken session had no way to find
// the file and the message was lost. The payload now names the media precisely: kind, file_id,
// size and mime, which is what the Telegram getFile API needs to fetch it.
export function mediaHint(message) {
  if (!message || typeof message !== "object") return "";
  const v = message.voice || message.audio || message.video_note || message.video;
  if (v && v.file_id) {
    const kind = message.voice ? "voice" : message.audio ? "audio" : message.video_note ? "video_note" : "video";
    return "[media] kind=" + kind + " file_id=" + v.file_id +
      " duration=" + (v.duration || 0) + " mime=" + (v.mime_type || "?") +
      " - fetch it with the Telegram getFile API before answering, then reply in the same chat.";
  }
  const photos = Array.isArray(message.photo) ? message.photo : [];
  const p = photos[photos.length - 1];
  if (p && p.file_id) {
    return "[media] kind=photo file_id=" + p.file_id +
      " - fetch it with the Telegram getFile API before answering, then reply in the same chat.";
  }
  const d = message.document;
  if (d && d.file_id) {
    return "[media] kind=document file_id=" + d.file_id + " name=" + (d.file_name || "?") +
      " mime=" + (d.mime_type || "?") +
      " - fetch it with the Telegram getFile API before answering, then reply in the same chat.";
  }
  return "";
}

// One un-retried, possibly cached GitHub read used to decide "is a session live", so a
// stale answer both misreported the outage (an 85-minute alarm while a run was up) and
// started a second session 16 seconds after the first. Every liveness decision goes
// through this: no cache, one retry, and a failure is a failure, never "no session".
async function sessionRuns(ghRepoApi, ghHeaders, perPage) {
  const url = ghRepoApi + "/actions/workflows/hermes.yml/runs?per_page=" + (perPage || 5) + "&_=" + Date.now();
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const r = await fetch(url, { headers: ghHeaders, cache: "no-store" });
      if (r.ok) {
        const j = await r.json();
        return { ok: true, runs: j.workflow_runs || [] };
      }
    } catch (e) { /* retried once below */ }
  }
  return { ok: false, runs: [] };
}

// A run held by the concurrency group sits at "pending"/"queued" and is just as alive as
// one at "in_progress": the gateway it is waiting to become must not be duplicated.
function activeSessions(runs) {
  return (runs || []).filter(r => r && r.status !== "completed");
}

async function dispatchRecently(env) {
  if (!env || !env.HERMES_CONTEXT) return 0;
  const rec = await kvReadJson(env, DISPATCH_KEY);
  const at = rec && Number(rec.at);
  return at ? Math.max(0, Math.round((Date.now() - at) / 1000)) : 0;
}

async function markDispatch(env) {
  if (!env || !env.HERMES_CONTEXT) return;
  try {
    await env.HERMES_CONTEXT.put(DISPATCH_KEY, JSON.stringify({ at: Date.now() }));
  } catch (e) { /* the guard is best effort, the dispatch already happened */ }
}

async function dispatchSession(ghRepoApi, ghHeaders, text, reason) {
  try {
    const r = await fetch(ghRepoApi + "/dispatches", {
      method: "POST",
      headers: ghHeaders,
      body: JSON.stringify({ event_type: "wake_hermes", client_payload: { initial_prompt: text || "", reason: reason || "watchdog_no_session" } })
    });
    return r.status === 204;
  } catch (e) {
    return false;
  }
}

async function alarm(tgBase, env, text) {
  for (const cid of env.ALLOWED_CHAT_ID.split(",")) {
    await fetch(tgBase + "/sendMessage", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ chat_id: cid.trim(), text: text })
    });
  }
}

function needsFullSession(message) {
  // Conservative on purpose: anything that is not plain text of ordinary length
  // goes to the full session, and so does anything this worker cannot classify.
  // A slow correct answer beats a fast wrong one.
  if (!message || typeof message.text !== "string") return true;   // photo, voice, document, sticker
  const text = message.text.trim();
  if (!text) return true;
  if (text.startsWith("/")) return true;                           // commands are the gateway's
  if (text.length > 600) return true;                              // long requests usually mean work
  return false;
}

async function thinPathIsHealthy(ghRepoApi, ghHeaders) {
  // Two failures in a row on real messages means the fast path is broken; route to
  // the full session until it proves itself again.
  try {
    const r = await fetch(ghRepoApi + "/actions/workflows/thin_answer.yml/runs?per_page=2", { headers: ghHeaders });
    if (!r.ok) return true;                                        // cannot read: do not block the fast path
    const data = await r.json();
    const runs = data.workflow_runs || [];
    if (runs.length < 2) return true;
    return !runs.every(x => x.conclusion === "failure");
  } catch (e) {
    return true;
  }
}

async function dispatchThin(ghRepoApi, ghHeaders, text, chatId, messageId) {
  try {
    const r = await fetch(ghRepoApi + "/actions/workflows/thin_answer.yml/dispatches", {
      method: "POST",
      headers: ghHeaders,
      body: JSON.stringify({ ref: "main", inputs: {
        message_text: text, chat_id: String(chatId),
        message_id: String(messageId), dry_run: "0"
      } })
    });
    return r.status === 204;
  } catch (e) {
    return false;
  }
}

// Is this run only a tail? The gateway step is the one that answers messages: if it has
// already completed and the run has sat past the grace period, the run is holding the
// concurrency group without a bot behind it. Read-only: this returns a verdict, it never
// cancels. The cancel belongs to session_chain.yml, which is the only actor allowed to do
// it (2026-12-06 incident: a cancel from here left the bot dark for 4.5 hours).
async function wedgedVerdict(ghRepoApi, ghHeaders, run, graceSeconds) {
  try {
    const jr = await fetch(ghRepoApi + "/actions/runs/" + run.id + "/jobs", { headers: ghHeaders });
    if (!jr.ok) return { wedged: false, why: "jobs unreadable HTTP " + jr.status };
    const jobs = (await jr.json()).jobs || [];
    const steps = (jobs[0] && jobs[0].steps) || [];
    const gw = steps.find(s => /Run model router and live Hermes gateway/.test(s.name || ""));
    if (!gw) return { wedged: false, why: "gateway step missing" };
    if (gw.status !== "completed" || !gw.completed_at) return { wedged: false, why: "gateway step " + gw.status };
    const sat = Math.round((Date.now() - Date.parse(gw.completed_at)) / 1000);
    if (sat < graceSeconds) return { wedged: false, why: "gateway finished " + sat + "s ago, inside the " + graceSeconds + "s grace" };
    return { wedged: true, sat: sat, run_number: run.run_number, status: run.status, why: "gateway finished " + sat + "s ago, run still " + run.status };
  } catch (e) {
    return { wedged: false, why: "probe failed: " + e };
  }
}

async function nudgeChain(ghRepoApi, ghHeaders) {
  try {
    const r = await fetch(ghRepoApi + "/actions/workflows/session_chain.yml/dispatches", {
      method: "POST",
      headers: ghHeaders,
      body: JSON.stringify({ ref: "main" })
    });
    return r.ok || r.status === 204;
  } catch (e) {
    return false;
  }
}

// --- edge fast path ---------------------------------------------------------
// An ordinary plain-text message can be answered here, at the edge, with no dispatch, no
// checkout and no install, so the floor is the model's own latency instead of a job's boot.
// Quality is kept by giving the worker the same context the thin job has: a memory summary
// and the last few turns, written to KV by the session on every save.
//
// Every piece of that is optional on purpose. With no KV binding, no model key, or a snapshot
// that cannot prove continuity, this path does not activate at all and the message takes the
// path it takes today. A missing binding must never be an error and must never be a blind
// answer: it is a hand-off.
const EDGE_KEY_PREFIX = "ctx:";
const BENCH_CHAT_ID = "900001";

// Bench chats 900001-900009: one per deploy run, so two runs that overlap cannot reset each
// other's fixtures mid-sequence. Nothing outside this range is ever accepted here.
function isBenchChat(chat) {
  return /^9000[0-9]{2}$/.test(String(chat || ""));
}
const BENCH_PROMPT = "قول جملة قصيرة ودودة عن القهوة.";  // chat, not work: no action verb
const EDGE_ALLOWED_FIELDS = ["chat_id", "summary", "turns", "last_inbound_msg_id", "written_at"];

function edgeEnabled(env) {
  return Boolean(env.HERMES_CONTEXT && env.EDGE_MODEL_KEY && env.EDGE_MODEL);
}

// Decide what the edge may CLAIM, without answering and without side effects. Answering is no
// longer gated: the edge always answers ordinary text, and this only says whether it can prove
// it holds this conversation (proven) or must answer additively (unproven). Reasons are short
// and safe to log: they name a condition, never user content.
async function edgePlan(env, chatId, messageId, text) {
  if (!env.EDGE_MODEL_KEY || !env.EDGE_MODEL) return { ok: false, reason: "no_model_key" };
  if (typeof text !== "string" || !text.trim()) return { ok: false, reason: "empty_text" };
  if (text.length > 600) return { ok: false, reason: "long_text" };
  if (text.startsWith("/")) return { ok: false, reason: "command" };
  if (!env.HERMES_CONTEXT) return { ok: true, proven: false, context: {}, reason: "no_context_binding" };
  let raw;
  try {
    raw = await env.HERMES_CONTEXT.get(EDGE_KEY_PREFIX + chatId);
  } catch (e) {
    return { ok: true, proven: false, context: {}, reason: "kv_read_failed" };
  }
  if (!raw) return { ok: true, proven: false, context: {}, reason: "no_snapshot" };
  let snap;
  try {
    snap = JSON.parse(raw);
  } catch (e) {
    return { ok: true, proven: false, context: {}, reason: "snapshot_unreadable" };
  }
  if (!snap || typeof snap !== "object") return { ok: true, proven: false, context: {}, reason: "snapshot_unreadable" };
  // Chat-scoped: a snapshot that names another chat is not this chat's context.
  if (String(snap.chat_id) !== String(chatId)) return { ok: true, proven: false, context: {}, reason: "chat_mismatch" };
  // Continuity is proved by the watermark, not by a clock: KV can serve a value that is a
  // minute stale in another colo, so a fresh written_at would prove nothing. The snapshot
  // must be exactly one turn behind this message, which is the only case where the model
  // sees the same conversation the thin job would.
  const last = Number(snap.last_inbound_msg_id);
  if (!Number.isFinite(last) || last !== Number(messageId) - 1) {
    // A gap means the turns in KV are not provably this conversation's latest state, so only
    // the summary survives, labelled as possibly stale by the prompt. The answer still goes
    // out, and the slow path is dispatched to produce the authoritative one.
    const staleCtx = {};
    if (snap.summary !== undefined) staleCtx.summary = snap.summary;
    return { ok: true, proven: false, context: staleCtx, reason: "watermark_gap" };
  }
  const ctx = {};
  for (const f of EDGE_ALLOWED_FIELDS) if (snap[f] !== undefined) ctx[f] = snap[f];
  return { ok: true, proven: true, context: ctx, reason: "watermark_match" };
}

async function edgeAnswer(env, plan, text) {
  const messages = buildMessages(plan, text);
  const res = await fetch(env.EDGE_MODEL_URL || "https://api.groq.com/openai/v1/chat/completions", {
    method: "POST",
    headers: { "Content-Type": "application/json", "Authorization": "Bearer " + env.EDGE_MODEL_KEY },
    body: JSON.stringify({ model: env.EDGE_MODEL, messages: messages, max_tokens: 700 })
  });
  if (!res.ok) return { ok: false, status: res.status };
  const data = await res.json();
  const reply = (((data.choices || [])[0] || {}).message || {}).content || "";
  if (!reply.trim()) return { ok: false, status: 0 };
  return { ok: true, reply: reply.trim() };
}

// --- edge tools: three bounded actions --------------------------------------
// A reminder, a note, and a question about the bot's own state. Small on purpose: no
// free-form code, no file access, no external HTTP, no money, and no message to anyone but the
// chats in ALLOWED_CHAT_ID. Anything that does not match one of the three exactly returns
// handled:false, and the message then takes the path it takes today.
const REM_KEY_PREFIX = "rem:";
const NOTE_KEY_PREFIX = "notes:";
const STATE_KEY_PREFIX = "state:";
const HEALTH_KEY = "health:tick";
const DISPATCH_KEY = "dispatch:last";
const REM_INDEX_KEY = "rem:index";

// The version alone cannot tell two deploys apart, so the deployed commit is stamped in by the
// deploy workflow (EDGE_BUILD). The health marker records both: that is what lets "the cron ran
// this build" be a fact instead of an inference.
function edgeBuild(env) {
  const sha = env && env.EDGE_BUILD ? String(env.EDGE_BUILD).slice(0, 12) : "dev";
  return EDGE_TOOLS_VERSION + ":" + sha;
}
const REMINDER_CAP = 20;
const NOTE_CAP = 50;

async function kvReadJson(env, key) {
  try {
    const raw = await env.HERMES_CONTEXT.get(key);
    if (!raw) return null;
    return JSON.parse(raw);
  } catch (e) { return null; }
}

async function kvReadList(env, key) {
  const v = await kvReadJson(env, key);
  return Array.isArray(v) ? v : [];
}

async function tgSend(tgBase, chatId, text, replyTo) {
  const body = { chat_id: chatId, text: String(text || "").slice(0, 4000) };
  if (replyTo) body.reply_to_message_id = replyTo;
  try {
    const r = await fetch(tgBase + "/sendMessage", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
    });
    return r.ok;
  } catch (e) { return false; }
}

// KV list() is eventually consistent, so a chat whose reminder was just written can be missing
// from it for up to a minute - which is exactly how a due reminder gets skipped. The index is a
// plain key listing the chats that hold reminders: it is written in the same handler as the
// reminder itself and read back with a get, so the tick does not depend on list() at all.
async function remIndexAdd(env, chat) {
  const idx = await kvReadList(env, REM_INDEX_KEY);
  if (!idx.includes(chat)) {
    idx.push(chat);
    await env.HERMES_CONTEXT.put(REM_INDEX_KEY, JSON.stringify(idx.slice(-200)));
  }
}

async function remIndexRemove(env, chat) {
  const idx = await kvReadList(env, REM_INDEX_KEY);
  const next = idx.filter(x => x !== chat);
  if (next.length !== idx.length) await env.HERMES_CONTEXT.put(REM_INDEX_KEY, JSON.stringify(next));
}

// One decision point for all three actions: {handled:true, kind, reply} when the edge did the
// thing, {handled:false, reason} when it did not. A message id already stored is a Telegram
// retry, not a second action, so it is answered without storing again.
async function runEdgeAction(env, chatId, messageId, text) {
  const kind = classifyAction(text);
  if (!kind) return { handled: false };
  if (!env.HERMES_CONTEXT) return { handled: false, reason: "no_context_binding" };
  const chat = String(chatId);
  const id = String(messageId || "");

  if (kind.kind === "state") {
    const state = await kvReadJson(env, STATE_KEY_PREFIX + chat);
    const ans = stateAnswer(state, Date.now());
    // Unproven facts are NOT turned into a status line: the message goes on to the normal
    // path, which answers additively and says it is checking.
    if (!ans.fresh) return { handled: false, reason: "state_unproven" };
    return { handled: true, kind: "state", reply: ans.text };
  }

  if (kind.kind === "reminder_show") {
    const list = await kvReadList(env, REM_KEY_PREFIX + chat);
    return { handled: true, kind: "reminder_show", reply: remindersList(list, Date.now()), count: list.length };
  }

  if (kind.kind === "note_show") {
    const list = await kvReadList(env, NOTE_KEY_PREFIX + chat);
    return { handled: true, kind: "note_show", reply: notesList(list), count: list.length };
  }

  if (kind.kind === "reminder_cancel") {
    const key = REM_KEY_PREFIX + chat;
    const list = await kvReadList(env, key);
    const pick = pickCancel(list, kind.rest);
    const only = pick.ok ? pick.entry : (pick.reason === "single" ? pick.candidates[0] : null);
    if (only) {
      const idx = list.indexOf(only);
      if (idx >= 0) list.splice(idx, 1);
      await env.HERMES_CONTEXT.put(key, JSON.stringify(list));
      if (!list.length) await remIndexRemove(env, chat);
      // Names exactly what it removed: a wrong match is visible in this one line.
      return { handled: true, kind: "reminder_cancel", reply: cancelDone("تذكير", only, Date.now()), cancelled: 1 };
    }
    if (pick.reason === "many") {
      return { handled: true, kind: "reminder_cancel", cancelled: 0,
        reply: cancelAmbiguous("تذكير", pick.candidates, pick.term || kind.rest, Date.now()) };
    }
    return { handled: true, kind: "reminder_cancel", cancelled: 0,
      reply: cancelNone("تذكير", pick.candidates, kind.rest, Date.now()) };
  }

  if (kind.kind === "note_cancel") {
    const key = NOTE_KEY_PREFIX + chat;
    const list = await kvReadList(env, key);
    const pick = pickCancel(list, kind.rest);
    const only = pick.ok ? pick.entry : (pick.reason === "single" ? pick.candidates[0] : null);
    if (only) {
      const idx = list.indexOf(only);
      if (idx >= 0) list.splice(idx, 1);
      await env.HERMES_CONTEXT.put(key, JSON.stringify(list));
      return { handled: true, kind: "note_cancel", reply: cancelDone("ملاحظة", only, Date.now()), cancelled: 1 };
    }
    if (pick.reason === "many") {
      return { handled: true, kind: "note_cancel", cancelled: 0,
        reply: cancelAmbiguous("ملاحظة", pick.candidates, pick.term || kind.rest, Date.now()) };
    }
    return { handled: true, kind: "note_cancel", cancelled: 0,
      reply: cancelNone("ملاحظة", pick.candidates, kind.rest, Date.now()) };
  }

  if (kind.kind === "note") {
    const key = NOTE_KEY_PREFIX + chat;
    const list = await kvReadList(env, key);
    if (id && list.some(e => e && e.id === id)) {
      return { handled: true, kind: "note", reply: noteConfirm(list.length), duplicate: true };
    }
    list.push({ id: id, ts: Date.now(), text: String(kind.rest).slice(0, 500) });
    const capped = list.slice(-NOTE_CAP);
    await env.HERMES_CONTEXT.put(key, JSON.stringify(capped));
    return { handled: true, kind: "note", reply: noteConfirm(capped.length), stored: true };
  }

  const when = parseWhen(kind.rest, Date.now());
  if (!when.ok && when.ambiguous) {
    // Ask one question and store nothing: a reminder at the wrong hour is worse than a question.
    return { handled: true, kind: "reminder", reply: when.question, asked: true };
  }
  if (!when.ok) return { handled: false, reason: "reminder_" + (when.reason || "unparsed") };
  const key = REM_KEY_PREFIX + chat;
  const list = await kvReadList(env, key);
  if (id && list.some(e => e && e.id === id)) {
    return { handled: true, kind: "reminder", reply: reminderConfirm(when, Date.now()), duplicate: true, at: when.atMs };
  }
  list.push({ id: id, at: when.atMs, text: reminderBody(kind.rest, when.matched), created: Date.now() });
  await env.HERMES_CONTEXT.put(key, JSON.stringify(list.slice(-REMINDER_CAP)));
  await remIndexAdd(env, chat);
  return { handled: true, kind: "reminder", reply: reminderConfirm(when, Date.now()), stored: true, at: when.atMs };
}

// The cron half: due reminders go out here, before anything else in the tick, because the rest
// of scheduled() can return early. Only chats in ALLOWED_CHAT_ID are ever messaged; a due
// reminder for any other chat is dropped instead of sent, so a test chat can never reach a
// person. dryRun reports what would happen and sends nothing.
async function fireReminders(env, tgBase, opts) {
  const nowMs = Number(opts && opts.nowMs) || Date.now();
  const dryRun = Boolean(opts && opts.dryRun);
  const res = { checked: 0, due: 0, fired: 0, skipped: 0, chats: 0, items: [] };
  if (!env.HERMES_CONTEXT) return res;
  const allowed = String(env.ALLOWED_CHAT_ID || "").split(",").map(x => x.trim()).filter(Boolean);
  let chats = (await kvReadList(env, REM_INDEX_KEY)).filter(x => typeof x === "string" && /^[0-9]{1,20}$/.test(x));
  // Discovery is best effort only: a reminder written before the index existed is still found.
  try {
    let cursor = undefined;
    for (let page = 0; page < 5; page++) {
      const listed = await env.HERMES_CONTEXT.list({ prefix: REM_KEY_PREFIX, cursor: cursor });
      for (const k of listed.keys || []) {
        const chat = k.name.slice(REM_KEY_PREFIX.length);
        if (/^[0-9]{1,20}$/.test(chat) && !chats.includes(chat)) chats.push(chat);
      }
      cursor = listed.list_complete ? null : listed.cursor;
      if (!cursor) break;
    }
  } catch (e) { /* the index alone is enough to fire reminders */ }
  res.chats = chats.length;
  for (const chat of chats) {
    const name = REM_KEY_PREFIX + chat;
    const entries = await kvReadList(env, name);
    res.checked++;
    if (!entries.length) { if (!dryRun) await remIndexRemove(env, chat); continue; }
    const split = splitDue(entries, nowMs);
    if (!split.due.length) continue;
    res.due += split.due.length;
    if (dryRun) {
      for (const e of split.due) res.items.push({ chat: chat, id: e.id, text: e.text, allowed: allowed.includes(chat) });
      continue;
    }
    if (!allowed.includes(chat)) {
      // Not a chat this bot may message. Drop it instead of retrying forever.
      res.skipped += split.due.length;
      await env.HERMES_CONTEXT.put(name, JSON.stringify(split.keep));
      if (!split.keep.length) await remIndexRemove(env, chat);
      continue;
    }
    const retry = [];
    for (const e of split.due) {
      const ok = await tgSend(tgBase, chat, "\u23f0 \u062a\u0630\u0643\u064a\u0631: " + String(e.text || "\u062a\u0630\u0643\u064a\u0631"));
      if (ok) res.fired++; else { res.skipped++; retry.push(e); }
    }
    const next = split.keep.concat(retry).slice(-REMINDER_CAP);
    await env.HERMES_CONTEXT.put(name, JSON.stringify(next));
    if (!next.length) await remIndexRemove(env, chat);
  }
  return res;
}

// Facts published by the session (config/edge_state.py). Validated here so a malformed or
// oversized body can never become a state answer.
export function statePlan(body) {
  if (!body || typeof body !== "object") return { ok: false, reason: "bad_body" };
  const chat = String(body.chat_id === undefined ? "" : body.chat_id);
  if (!/^[0-9]{1,20}$/.test(chat)) return { ok: false, reason: "bad_chat_id" };
  const served = body.last_served && typeof body.last_served === "object" ? body.last_served : {};
  const ledger = body.ledger && typeof body.ledger === "object" ? body.ledger : {};
  const pick = (v, n) => (typeof v === "string" ? v.slice(0, n) : "");
  const models = (Array.isArray(ledger.models) ? ledger.models : [])
    .filter(x => x && typeof x === "object")
    .slice(0, 5)
    .map(x => ({ model: pick(x.model, 60), n: Number(x.n) || 0 }));
  const total = Number(ledger.total) || 0;
  if (!served.model && !total) return { ok: false, reason: "empty_state" };
  return { ok: true, value: {
    chat_id: Number(chat),
    last_served: {
      model: pick(served.model, 80), provider: pick(served.provider, 40),
      key: pick(served.key, 40), group: pick(served.group, 40), fallback_from: pick(served.fallback_from, 80)
    },
    ledger: { total: total, models: models },
    written_at: Math.floor(Date.now() / 1000)
  } };
}

// SNAPSHOT auth is DERIVED, not a second stored secret: HMAC-SHA256 of a fixed label keyed by
// the webhook secret both sides already hold. The derived value is never stored anywhere, it
// is recomputed on each side, and it does not equal the webhook secret - so leaking it hands
// an attacker nothing beyond what HMAC gives them, which for a secret of that length is
// nothing practical.
const SNAPSHOT_LABEL = "hermes-snapshot-v1";
const PROBE_LABEL = "probe:v1";

async function derivedToken(secret, label) {
  if (!secret) return "";
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(label));
  return Array.from(new Uint8Array(sig)).map(b => b.toString(16).padStart(2, "0")).join("");
}

// The other half of the edge path: something has to WRITE the snapshot the gate reads. Until
// now nothing did, so every real chat got "no_snapshot" and the edge never answered. The
// session posts its summary and last turns here after each save; the endpoint is dead unless
// SNAPSHOT_TOKEN is set and presented, so it cannot be written to by anyone who finds the URL.
export function snapshotPlan(body) {
  if (!body || typeof body !== "object") return { ok: false, reason: "bad_body" };
  const chat = String(body.chat_id === undefined ? "" : body.chat_id);
  if (!/^[0-9]{1,20}$/.test(chat)) return { ok: false, reason: "bad_chat_id" };
  const last = Number(body.last_inbound_msg_id);
  if (!Number.isFinite(last) || last < 0) return { ok: false, reason: "bad_watermark" };
  const summary = typeof body.summary === "string" ? body.summary.slice(0, 4000) : "";
  const turns = (Array.isArray(body.turns) ? body.turns : [])
    .filter(t => t && typeof t === "object" && typeof t.text === "string")
    .slice(-6)
    .map(t => ({ role: t.role === "assistant" ? "assistant" : "user", text: String(t.text).slice(0, 2000) }));
  if (!summary && !turns.length) return { ok: false, reason: "empty_snapshot" };
  return { ok: true, value: { chat_id: Number(chat), summary: summary, turns: turns, last_inbound_msg_id: last, written_at: Math.floor(Date.now() / 1000) } };
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const tgBase = "https://api.telegram.org/bot" + env.TELEGRAM_TOKEN;

    // External event notifications (services can POST here to reach the user)
    if (url.pathname === "/webhook/event" && request.method === "POST") {
      const eventData = await request.json();
      const summary = JSON.stringify(eventData).slice(0, 800);
      for (const cid of env.ALLOWED_CHAT_ID.split(",")) {
        await fetch(tgBase + "/sendMessage", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            chat_id: cid.trim(),
            text: "🔔 إشعار حدث خارجي جديد:\n" + summary
          })
        });
      }
      return new Response("Event Forwarded", { status: 200 });
    }

    // Routing self-test: reports whether the edge path WOULD answer, with no sends and no
    // user data. This exists so the degradation can be proved on the deployed worker instead
    // of inferred from the code.
    if (url.pathname === "/selftest" && request.method === "GET") {
      // The denial guard, read off the DEPLOYED code: the unproven prompt must ban the
      // "I have no information about you" answer in words, and the replacement line must not
      // itself deny memory. Booleans only, no user data, no model call.
      if (url.searchParams.get("denial") === "1") {
        const up = systemPromptFor(false, "").map(m => m.content).join("\n");
        return new Response(JSON.stringify({
          prompt_bans_denial: /ما عندكش معلومات|م��اعد محايد/.test(up),
          prompt_says_memory: /عندك ذاكرة/.test(up),
          safe_line_ok: deniesMemory(safeUnprovenLine()) === false,
          catches_real_bad: deniesMemory("أنا مساعد ذكاء اصطناعي محايد، وما عندي أي معلومات شخصية عنك."),
          flags_good_reply: deniesMemory("عندي سياق عنك، بستأكد من الجلسة الكاملة قبل ما أجاوب.")
        }), { status: 200, headers: { "Content-Type": "application/json" } });
      }
      const plan = await edgePlan(env, url.searchParams.get("chat") || "0", url.searchParams.get("msg") || "1", url.searchParams.get("text") || "hello");
      const verdict = plan.ok ? afterFastAnswer(plan, url.searchParams.get("text") || "hello") : null;
      return new Response(JSON.stringify({
        edge_enabled: edgeEnabled(env), would_answer: plan.ok, reason: plan.reason || null,
        claim: verdict ? verdict.claim : null, follow_up: verdict ? verdict.dispatchSlow : null
      }), {
        status: 200, headers: { "Content-Type": "application/json" }
      });
    }

    // Benchmark seam: runs the REAL edge answer - the same gate, the same snapshot read, the
    // same model call - for one fixed synthetic chat id, and returns measured timings. It is
    // dead unless BENCH_TOKEN is set and the caller presents it in x-bench-token, and it
    // refuses every chat id except the fixed test one, so it can never answer for a person.
    if (url.pathname === "/bench" && request.method === "GET") {
      const tok = request.headers.get("x-bench-token") || "";
      // Either the per-run bench secret or the derived snapshot token: both are held only by
      // the deploy workflow and the session, and both are useless for anything but this seam.
      const benchOk = Boolean(env.BENCH_TOKEN) && tok === env.BENCH_TOKEN;
      const derivedOk = tok && tok === (await derivedToken(env.TELEGRAM_TOKEN, SNAPSHOT_LABEL));
      if (!benchOk && !derivedOk) return new Response("Not Found", { status: 404 });
      const chat = url.searchParams.get("chat") || "";
      if (!isBenchChat(chat)) {
        return new Response(JSON.stringify({ error: "refused: fixed test chat only" }), {
          status: 400, headers: { "Content-Type": "application/json" }
        });
      }
      const text = url.searchParams.get("text") || BENCH_PROMPT;
      const t0 = Date.now();
      const plan = await edgePlan(env, chat, url.searchParams.get("msg") || "", text);
      const t1 = Date.now();
      if (!plan.ok) {
        return new Response(JSON.stringify({ ok: false, reason: plan.reason, gate_ms: t1 - t0 }), {
          status: 200, headers: { "Content-Type": "application/json" }
        });
      }
      const ans = await edgeAnswer(env, plan, text);
      const t2 = Date.now();
      const verdict = afterFastAnswer(plan, text);
      return new Response(JSON.stringify({
        ok: ans.ok, status: ans.status || null, gate_ms: t1 - t0, model_ms: t2 - t1,
        total_ms: t2 - t0, reply_len: (ans.reply || "").length,
        claim: verdict.claim, follow_up: verdict.dispatchSlow, gate_reason: plan.reason
      }), { status: 200, headers: { "Content-Type": "application/json" } });
    }

    // Snapshot write from the session (see snapshotPlan above).
    if (url.pathname === "/snapshot" && request.method === "POST") {
      const tok = request.headers.get("x-snapshot-token") || "";
      const expect = await derivedToken(env.TELEGRAM_TOKEN, SNAPSHOT_LABEL);
      if (!expect || tok !== expect) return new Response("Not Found", { status: 404 });
      if (!env.HERMES_CONTEXT) {
        return new Response(JSON.stringify({ ok: false, reason: "no_context_binding" }), {
          status: 503, headers: { "Content-Type": "application/json" }
        });
      }
      let body = null;
      try { body = await request.json(); } catch (e) { body = null; }
      const plan = snapshotPlan(body);
      if (!plan.ok) {
        return new Response(JSON.stringify({ ok: false, reason: plan.reason }), {
          status: 400, headers: { "Content-Type": "application/json" }
        });
      }
      await env.HERMES_CONTEXT.put(EDGE_KEY_PREFIX + plan.value.chat_id, JSON.stringify(plan.value));
      console.log("snapshot: wrote ctx:" + plan.value.chat_id + " turns=" + plan.value.turns.length +
        " watermark=" + plan.value.last_inbound_msg_id);
      return new Response(JSON.stringify({ ok: true, watermark: plan.value.last_inbound_msg_id }), {
        status: 200, headers: { "Content-Type": "application/json" }
      });
    }

    // Edge tools seam: runs the REAL action path for the fixed bench chat - the same matcher,
    // the same KV keys, the same reply text a person would get. It refuses every chat id except
    // the bench one, so it can never act for a person.
    if (url.pathname === "/bench_action" && request.method === "GET") {
      const tok = request.headers.get("x-bench-token") || "";
      const benchOk = Boolean(env.BENCH_TOKEN) && tok === env.BENCH_TOKEN;
      const derivedOk = tok && tok === (await derivedToken(env.TELEGRAM_TOKEN, SNAPSHOT_LABEL));
      if (!benchOk && !derivedOk) return new Response("Not Found", { status: 404 });
      const chat = url.searchParams.get("chat") || "";
      if (!isBenchChat(chat)) {
        return new Response(JSON.stringify({ error: "refused: fixed test chat only" }), {
          status: 400, headers: { "Content-Type": "application/json" }
        });
      }
      if (!env.HERMES_CONTEXT) {
        return new Response(JSON.stringify({ ok: false, reason: "no_context_binding" }), {
          status: 503, headers: { "Content-Type": "application/json" }
        });
      }
      if (url.searchParams.get("reset") === "1") {
        await env.HERMES_CONTEXT.delete(REM_KEY_PREFIX + chat);
        await env.HERMES_CONTEXT.delete(NOTE_KEY_PREFIX + chat);
        await env.HERMES_CONTEXT.delete(STATE_KEY_PREFIX + chat);
        await remIndexRemove(env, chat);
        return new Response(JSON.stringify({ ok: true, reset: true, version: EDGE_TOOLS_VERSION }), {
          status: 200, headers: { "Content-Type": "application/json" }
        });
      }
      if (url.searchParams.get("due") === "1") {
        // Seed one already-due reminder for the bench chat, then run the SAME firing code the
        // cron runs, in dry-run: nothing is sent anywhere.
        const key = REM_KEY_PREFIX + chat;
        const entries = await kvReadList(env, key);
        entries.push({ id: "bench-due", at: Date.now() - 1000, text: "bench due reminder", created: Date.now() });
        await env.HERMES_CONTEXT.put(key, JSON.stringify(entries.slice(-REMINDER_CAP)));
        const t0 = Date.now();
        const fire = await fireReminders(env, tgBase, { nowMs: Date.now(), dryRun: true });
        // The dry run proved selection; remove the seeded entry so it cannot leak into the
        // counts the later cases assert on. A test that leaves state behind makes the next
        // assertion pass or fail by luck.
        const cleaned = entries.slice(-REMINDER_CAP).filter(e => e && e.id !== "bench-due");
        await env.HERMES_CONTEXT.put(key, JSON.stringify(cleaned));
        return new Response(JSON.stringify({
          ok: true, kind: "fire", dry_run: true, ms: Date.now() - t0,
          due: fire.due, checked: fire.checked, items: fire.items.slice(0, 4), version: EDGE_TOOLS_VERSION
        }), { status: 200, headers: { "Content-Type": "application/json" } });
      }
      const text = url.searchParams.get("text") || "";
      const t0 = Date.now();
      const act = await runEdgeAction(env, chat, url.searchParams.get("msg") || "", text);
      const ms = Date.now() - t0;
      const notes = await kvReadList(env, NOTE_KEY_PREFIX + chat);
      const rems = await kvReadList(env, REM_KEY_PREFIX + chat);
      return new Response(JSON.stringify({
        ok: true, kind: act.kind || null, handled: Boolean(act.handled), reason: act.reason || null,
        asked: Boolean(act.asked), stored: Boolean(act.stored), duplicate: Boolean(act.duplicate),
        reply: String(act.reply || "").slice(0, 300), reply_len: String(act.reply || "").length,
        notes: notes.length, reminders: rems.length, at: act.at || null, ms: ms, version: EDGE_TOOLS_VERSION
      }), { status: 200, headers: { "Content-Type": "application/json" } });
    }

    // What the deployed code is, and whether its cron has run since this build: this is how
    // "the reminder clock is wired" gets proved instead of inferred.
    // Token-free build stamp (owner via main 2026-12-16): "is the commit I just pushed the one
    // serving traffic?" is answered by reading a URL, with no BENCH_TOKEN in anyone's hands.
    // It returns only the public repo's sha and the deploy time, nothing else.
    if (url.pathname === "/build" && request.method === "GET") {
      return new Response(JSON.stringify({
        build: edgeBuild(env),
        build_full: env && env.EDGE_BUILD ? String(env.EDGE_BUILD) : "dev",
        deployed_at: env && env.EDGE_DEPLOYED_AT ? String(env.EDGE_DEPLOYED_AT) : null,
        now: new Date().toISOString()
      }), { status: 200, headers: { "Content-Type": "application/json" } });
    }

    if (url.pathname === "/edge_health" && request.method === "GET") {
      const tok = request.headers.get("x-bench-token") || "";
      const benchOk = Boolean(env.BENCH_TOKEN) && tok === env.BENCH_TOKEN;
      const derivedOk = tok && tok === (await derivedToken(env.TELEGRAM_TOKEN, SNAPSHOT_LABEL));
      if (!benchOk && !derivedOk) return new Response("Not Found", { status: 404 });
      const tick = await kvReadJson(env, HEALTH_KEY);
      return new Response(JSON.stringify({
        version: edgeBuild(env), kv: Boolean(env.HERMES_CONTEXT), tick: tick
      }), { status: 200, headers: { "Content-Type": "application/json" } });
    }

    // State facts from the session (see statePlan above). Same derived token as /snapshot.
    // 2026-12-14: a bare urllib user agent is refused with 403 at the edge before this code
    // runs, so config/edge_state.py names itself (hermes-edge-state/1.0). A 403 here is
    // therefore not a token problem - check the caller's user agent first.
    // Page probe (owner via main 2026-12-15): the goals watches cannot check Payhip from a
    // runner - the store answers 403 to a datacenter address while the page is up. Cloudflare's
    // egress does get it, so the check comes through here and the worker returns ONLY the status
    // and the page title: no body, no cookies, nothing private.
    if (url.pathname === "/probe" && request.method === "GET") {
      const tok = request.headers.get("x-probe-token") || "";
      const expect = await derivedToken(env.TELEGRAM_TOKEN, PROBE_LABEL);
      if (!tok || tok !== expect) {
        return new Response(JSON.stringify({ ok: false, error: "unauthorized" }),
          { status: 403, headers: { "content-type": "application/json" } });
      }
      const target = url.searchParams.get("url") || "";
      if (!/^https?:\/\/[^\s]+$/i.test(target)) {
        return new Response(JSON.stringify({ ok: false, error: "bad url" }),
          { status: 400, headers: { "content-type": "application/json" } });
      }
      try {
        const r = await fetch(target, {
          redirect: "follow",
          headers: { "user-agent": "Mozilla/5.0 (compatible; hermes-watch/1.0)", accept: "text/html" },
        });
        let title = "";
        const ct = r.headers.get("content-type") || "";
        if (ct.includes("text/html")) {
          const body = (await r.text()).slice(0, 200000);
          const m = body.match(/<title[^>]*>([\s\S]{0,200}?)<\/title>/i);
          title = m ? m[1].replace(/\s+/g, " ").trim() : "";
        }
        return new Response(JSON.stringify({ ok: true, status: r.status, title }),
          { status: 200, headers: { "content-type": "application/json" } });
      } catch (e) {
        return new Response(JSON.stringify({ ok: false, error: String(e).slice(0, 120) }),
          { status: 200, headers: { "content-type": "application/json" } });
      }
    }

    if (url.pathname === "/state" && request.method === "POST") {
      const tok = request.headers.get("x-snapshot-token") || "";
      const expect = await derivedToken(env.TELEGRAM_TOKEN, SNAPSHOT_LABEL);
      if (!expect || tok !== expect) return new Response("Not Found", { status: 404 });
      if (!env.HERMES_CONTEXT) {
        return new Response(JSON.stringify({ ok: false, reason: "no_context_binding" }), {
          status: 503, headers: { "Content-Type": "application/json" }
        });
      }
      let body = null;
      try { body = await request.json(); } catch (e) { body = null; }
      const plan = statePlan(body);
      if (!plan.ok) {
        return new Response(JSON.stringify({ ok: false, reason: plan.reason }), {
          status: 400, headers: { "Content-Type": "application/json" }
        });
      }
      await env.HERMES_CONTEXT.put(STATE_KEY_PREFIX + plan.value.chat_id, JSON.stringify(plan.value));
      console.log("state: wrote state:" + plan.value.chat_id + " served=" + (plan.value.last_served.model || "none") +
        " ledger=" + plan.value.ledger.total);
      return new Response(JSON.stringify({
        ok: true, chat_id: plan.value.chat_id, served: plan.value.last_served.model || null,
        ledger: plan.value.ledger.total
      }), { status: 200, headers: { "Content-Type": "application/json" } });
    }

    if (request.method !== "POST") return new Response("OK");
    const update = await request.json();
    const message = update.message;

    const allowedIds = env.ALLOWED_CHAT_ID.split(",").map(s => s.trim());
    if (!message || !allowedIds.includes(String(message.chat.id))) {
      return new Response("OK");
    }

    const ghRepoApi = "https://api.github.com/repos/" + env.GITHUB_REPO;
    const ghHeaders = {
      "Authorization": "Bearer " + env.GITHUB_PAT,
      "Accept": "application/vnd.github+json",
      "User-Agent": "Hermes-Smart-Bridge"
    };

    // Thin first for an ordinary message: a plain-text turn is answered by a job
    // that boots in about ten seconds instead of one that pulls a 1.1 GB image.
    // The webhook stays here, so the next message routes the same way and no
    // second poller ever exists.
    let answeredFast = false;
    if (!needsFullSession(message)) {
      // Edge tools first: a reminder, a note, or a question about the bot's own state is done
      // here in a few milliseconds, with no dispatch and no model call. Anything that does not
      // match one of the three falls through to the paths below exactly as before.
      const action = await runEdgeAction(env, message.chat.id, message.message_id, message.text);
      if (action.handled) {
        const sentAction = await tgSend(tgBase, message.chat.id, action.reply, message.message_id);
        if (sentAction) {
          console.log("route=edge action=" + action.kind + (action.asked ? " asked=yes" : "") +
            (action.stored ? " stored=yes" : "") + (action.duplicate ? " duplicate=yes" : "") +
            " chat=" + message.chat.id + " len=" + message.text.length +
            " reply_len=" + String(action.reply || "").length);
          return new Response("OK");
        }
        console.log("route=full reason=edge_action_send_failed kind=" + action.kind + " chat=" + message.chat.id);
      } else if (action.reason) {
        console.log("edge action: skipped reason=" + action.reason + " chat=" + message.chat.id);
      }
      // Edge first: same context as the thin job, no job at all. A reason other than ok is
      // logged and the message falls through to the path it would have taken anyway.
      const plan = await edgePlan(env, message.chat.id, message.message_id, message.text);
      if (plan.ok) {
        const ans = await edgeAnswer(env, plan, message.text);
        if (ans.ok) {
          // The denial guard: an unproven answer that says "I have no information about you",
          // or calls itself a neutral assistant, is false and cold. Replace it with the honest
          // additive line and make sure the slow path still delivers the real answer.
          const base = afterFastAnswer(plan, message.text);
          let reply = ans.reply;
          let guarded = false;
          if (base.claim === "unproven" && deniesMemory(reply)) {
            reply = safeUnprovenLine();
            guarded = true;
          }
          const sentEdge = await fetch(tgBase + "/sendMessage", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ chat_id: message.chat.id, text: reply, reply_to_message_id: message.message_id })
          });
          if (sentEdge.ok) {
            // Answer-first: the reply is out. A proven claim on plain chat ends here; anything
            // else - unproven context, or real work - still goes to the slow path so the
            // authoritative answer follows as a second message.
            const verdict = { claim: base.claim, dispatchSlow: base.dispatchSlow || guarded };
            answeredFast = true;
            console.log("route=edge reason=answered claim=" + verdict.claim + " follow_up=" + (verdict.dispatchSlow ? "yes" : "no") +
              " guarded=" + (guarded ? "yes" : "no") +
              " gate=" + plan.reason + " chat=" + message.chat.id + " len=" + message.text.length + " reply_len=" + reply.length);
            if (!verdict.dispatchSlow) return new Response("OK");
          } else {
            console.log("route=full reason=edge_send_failed chat=" + message.chat.id);
          }
        } else {
          console.log("route=full reason=edge_model_failed status=" + ans.status + " chat=" + message.chat.id);
        }
      } else {
        console.log("route=thin edge_skipped=" + plan.reason + " chat=" + message.chat.id);
      }
      const healthy = await thinPathIsHealthy(ghRepoApi, ghHeaders);
      const runs0 = await sessionRuns(ghRepoApi, ghHeaders, 5);
      const runsData0 = { workflow_runs: runs0.runs };
      // Only a run that is actually executing owns the Telegram poller. A run that
      // is queued or waiting on the concurrency group has not started, and the
      // backstop deliberately keeps one of those behind every session, so counting
      // it here would make the thin path unreachable for good.
      const liveSession = (runsData0.workflow_runs || []).find(r => r.status === "in_progress");
      if (healthy && !liveSession) {
        const recorded = await writePending(ghHeaders, message.chat.id, message.message_id, message.text);
        const sent = recorded && await dispatchThin(ghRepoApi, ghHeaders, message.text, message.chat.id, message.message_id);
        if (sent) {
          console.log("route=thin reason=plain_text chat=" + message.chat.id + " len=" + message.text.length + " msg=" + message.message_id);
          return new Response("OK");
        }
        if (recorded) await deletePending(ghHeaders, pendingPath(message.chat.id, message.message_id), null);
        console.log("route=full reason=thin_dispatch_failed chat=" + message.chat.id + " len=" + message.text.length);
      } else {
        console.log("route=full reason=" + (liveSession ? "session_live" : "thin_unhealthy") + " chat=" + message.chat.id + " len=" + message.text.length);
      }
    } else {
      console.log("route=full reason=needs_session chat=" + message.chat.id);
    }

    // Same scoped query as the watchdog: only the session workflow, and any status other
    // than "completed" counts as active (a run held by the concurrency group sits at
    // "pending", and the repo-wide last-3 window hid the live session behind pages builds).
    const runsNow = await sessionRuns(ghRepoApi, ghHeaders, 5);
    const activeRun = activeSessions(runsNow.runs)[0];

    if (activeRun) {
      // Session already starting: the gateway will pick the message up from
      // Telegram's pending queue on cold boot. If the edge already answered, stay quiet -
      // a queue notice after a real answer is noise that contradicts it.
      // Park the message before answering (owner via main 2026-12-18). The gateway cannot pick it
      // up from Telegram on cold boot, so the old comment here was wrong: the edge said "starting"
      // and nothing ever carried the message. writePending puts it in the vault ledger, and the
      // boot reads the oldest entry as its prompt.
      const parked = await writePending(ghHeaders, message.chat.id, message.message_id,
        message.text || mediaHint(message) || "(رسالة بدون نص)");
      console.log("parked: session_active chat=" + message.chat.id + " msg=" + message.message_id + " ok=" + parked);
      if (!answeredFast) {
        await fetch(tgBase + "/sendMessage", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            chat_id: message.chat.id,
            text: "⏳ خادم Hermes قيد الإقلاع بالفعل... انتظر لحظات وسأرد عليك تلقائياً."
          })
        });
      }
      return new Response("OK");
    }

    if (!answeredFast) {
      await fetch(tgBase + "/sendMessage", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chat_id: message.chat.id,
          text: "🌅 جاري إيقاظ خادم Hermes... وصلت رسالتك وسأنفذها فور الإقلاع."
        })
      });
    }

    // Owner 54844382: a user message clears the PAUSED flag in the private
    // vault repo BEFORE dispatching, so the run's pause guard lets it through.
    try {
      const vaultApi = "https://api.github.com/repos/ysrg2003/hermes-agent-vault/contents/.hermes-memory/PAUSED";
      const cur = await fetch(vaultApi, { headers: ghHeaders });
      if (cur.ok) {
        const meta = await cur.json();
        await fetch(vaultApi, {
          method: "DELETE",
          headers: ghHeaders,
          body: JSON.stringify({ message: "unpause: user message", sha: meta.sha })
        });
      }
    } catch (e) { /* not paused or repo unreachable - dispatch anyway */ }

    // A dispatch GitHub has not listed yet looks exactly like "no session": that is how
    // one message in flight started two sessions 16 seconds apart. Re-read, then refuse
    // while a run is up or one was dispatched moments ago.
    const recheck = await sessionRuns(ghRepoApi, ghHeaders, 5);
    if (recheck.ok && activeSessions(recheck.runs).length > 0) {
      console.log("dispatch_skipped: session appeared before dispatch chat=" + message.chat.id);
      return new Response("OK");
    }
    const sinceDispatch = await dispatchRecently(env);
    if (sinceDispatch < 180) {
      console.log("dispatch_skipped: one was sent " + sinceDispatch + "s ago chat=" + message.chat.id);
      return new Response("OK");
    }

    const firstText = message.text || mediaHint(message) || "(رسالة بدون نص)";
    const dispatchedNow = await fetch(ghRepoApi + "/dispatches", {
      method: "POST",
      headers: ghHeaders,
      body: JSON.stringify({
        event_type: "wake_hermes",
        client_payload: { initial_prompt: firstText, reason: "user_message" }
      })
    });
    if (dispatchedNow.status === 204) await markDispatch(env);

    // Hand message delivery back to the gateway's long polling.
    await fetch(tgBase + "/deleteWebhook");

    return new Response("OK");
  },

  async scheduled(event, env, ctx) {
    const ghRepoApi = "https://api.github.com/repos/" + env.GITHUB_REPO;
    const ghHeaders = {
      "Authorization": "Bearer " + env.GITHUB_PAT,
      "Accept": "application/vnd.github+json",
      "User-Agent": "Hermes-Watchdog"
    };
    const tgBase = "https://api.telegram.org/bot" + env.TELEGRAM_TOKEN;

    // Edge tools clock, first: the rest of this tick can return early, and a due reminder must
    // not depend on GitHub being reachable.
    let rem = { checked: 0, due: 0, fired: 0, skipped: 0 };
    try {
      rem = await fireReminders(env, tgBase, { nowMs: Date.now(), dryRun: false });
      console.log("reminders: chats=" + rem.chats + " checked=" + rem.checked + " due=" + rem.due + " fired=" + rem.fired + " skipped=" + rem.skipped);
    } catch (e) {
      console.log("reminders: FAILED " + ((e && e.message) || "error"));
    }
    try {
      if (env.HERMES_CONTEXT) {
        const prev = await kvReadJson(env, HEALTH_KEY);
        await env.HERMES_CONTEXT.put(HEALTH_KEY, JSON.stringify({
          v: edgeBuild(env), at: Date.now(), ticks: (Number(prev && prev.ticks) || 0) + 1,
          due: rem.due, fired: rem.fired
        }));
      }
    } catch (e) { /* the health marker is evidence, never a reason to skip the tick */ }

    // Only the session workflow matters here: a run held by the concurrency group sits at
    // "pending", and the repo-wide last-3 window used to hide the live session behind pages
    // builds, which is what made this watchdog act on a session that was up.
    const runsNow = await sessionRuns(ghRepoApi, ghHeaders, 10);
    if (!runsNow.ok) {
      console.log("watchdog: could not read runs, doing nothing");
      return;
    }
    const allRuns = runsNow.runs;
    const activeRun = allRuns.find(r => r.status !== "completed");
    // How old the newest run is. A run created seconds ago is the one this tick must not
    // duplicate: the session's own shutdown relay never touches the KV marker, and Cloudflare
    // KV writes are eventually consistent, so the marker alone let a second dispatch through
    // 16 seconds after the first (three runs in 21 seconds at 01:15-01:20Z on 2026-12-16).
    const newestAt = allRuns.reduce((m, r) => Math.max(m, Date.parse(r.created_at || "") || 0), 0);
    const newestAge = newestAt ? Math.round((Date.now() - newestAt) / 1000) : 1e9;

    // Wedged tail probe (read-only). A run whose gateway step has completed and sat past
    // the grace period holds the concurrency slot with no bot behind it; session_chain.yml
    // is asked to look, and it decides whether to cancel. Nothing is cancelled here.
    const GRACE = Number(env.WEDGED_GRACE_SECONDS || "300");
    let wedged = null;
    for (const r of allRuns.filter(x => x.status === "in_progress")) {
      const v = await wedgedVerdict(ghRepoApi, ghHeaders, r, GRACE);
      console.log("tick: run=" + r.id + " wedged=" + v.wedged + " (" + v.why + ")");
      if (v.wedged) { wedged = Object.assign({}, r, { sat: v.sat }); break; }
    }
    if (wedged) {
      // Nudge on every tick while the run stays wedged: one nudge that dies silently would
      // leave the bot dark until the 350-minute timeout. The only skip is a chain run that
      // started seconds ago, so repeated ticks cannot stack duplicate runs for one wedge.
      const chainRes = await fetch(ghRepoApi + "/actions/workflows/session_chain.yml/runs?per_page=3", { headers: ghHeaders });
      let chainBusy = 0, chainFresh = false;
      if (chainRes.ok) {
        const cd = await chainRes.json();
        const live = (cd.workflow_runs || []).filter(x => ["in_progress", "queued", "pending", "waiting"].includes(x.status));
        chainBusy = live.length;
        // 420 s clears the 364 s worst boot - a cold pull inside a boot, since the pull alone is
        // 89 s - so a chain still booting is never treated as stale; the value used is logged.
        const CHAIN_FRESH_MS = Number(env.CHAIN_FRESH_SECONDS || "420") * 1000;
        chainFresh = live.some(x => x.created_at && (Date.now() - Date.parse(x.created_at)) < CHAIN_FRESH_MS);
      }
      if (chainFresh) {
        console.log("tick: verdict=wedged run=" + wedged.id + " session_chain started inside the "
          + (CHAIN_FRESH_MS / 1000) + "s freshness window, letting it act");
        return;
      }
      const asked = await nudgeChain(ghRepoApi, ghHeaders);
      console.log("tick: verdict=wedged run=" + wedged.id + " asked_session_chain=" + (asked ? "sent" : "FAILED"));
      // Three consecutive ticks with the same wedged run and no chain run acting on it.
      if (wedged.sat >= 900 && chainBusy === 0) {
        const line = new Date().toISOString() + " | ESCALATE | wedged session run=" + wedged.id +
          " run_number=" + (wedged.run_number || "?") + " gateway_finished_" + wedged.sat +
          "s_ago status=" + wedged.status +
          " | three consecutive ticks, no session_chain run appeared: the bot is dark until this run ends";
        const wrote = await appendEscalation(ghHeaders, line);
        console.log("tick: verdict=wedged run=" + wedged.id + " escalate_written=" + (wrote ? "yes" : "FAILED"));
      }
      return;
    }

    // Permanent session: keep ONE successor queued behind the live session, so the handoff
    // costs a boot instead of a boot plus a cron wait. This lives here, not in
    // session_chain.yml, because that workflow's cron has fired three times in two days while
    // this tick runs every five minutes. A paused bot gets no successor: /stop must mean stop.
    const running = allRuns.filter(r => r.status === "in_progress");
    const queued = allRuns.filter(r => r.status === "pending" || r.status === "queued" || r.status === "waiting");
    // Ages from measured boots, not a guess (owner via main 2026-12-16). Eight boots measured
    // from run creation to the gateway answering: 309, 336, 364, 365, 373, 382, 383, 414 s.
    // Median 369 s, worst 414 s. The successor guard sits above the WORST case so a boot in
    // progress is never mistaken for a dead session, which is what armed two successors.
    if (running.length === 1 && queued.length === 0 && newestAge > 600) {
      if (await vaultPaused(ghHeaders)) {
        console.log("successor: paused, not arming");
      } else {
        const armed = await dispatchSession(ghRepoApi, ghHeaders, "", "chain_successor");
        console.log("successor: running=" + running.length + " queued=0 dispatched=" + (armed ? "sent" : "FAILED"));
      }
    } else {
      console.log("successor: running=" + running.length + " queued=" + queued.length +
        " newest_age_s=" + newestAge + " nothing to do");
    }

    if (activeRun) {
      console.log("tick: verdict=live run=" + activeRun.id + " status=" + activeRun.status);
      console.log("watchdog: run " + activeRun.id + " is " + activeRun.status + ", nothing to do");
      const { state, sha } = await readOutage(ghHeaders);
      if (state && state.since) {
        await writeOutage(ghHeaders, { since: null, alerted: false }, sha);
        console.log("watchdog: session is back, outage state cleared");
      }
      return;
    }

    // No session. Arm the cold-start path first, then start one.
    if (env.WORKER_URL) {
      await fetch(tgBase + "/setWebhook?url=" + env.WORKER_URL);
      console.log("watchdog: no active run, webhook armed");
    }
    if (await vaultPaused(ghHeaders)) {
      console.log("tick: verdict=paused, not dispatching");
      console.log("watchdog: PAUSED set by /stop, not dispatching");
      return;
    }

    // Ledger sweep: any message that a thin run claimed or never claimed, and
    // that nobody answered inside the window, goes to the full session.
    await ledgerSweep(ghRepoApi, ghHeaders, Number(env.PENDING_TIMEOUT_MINUTES || "8"));

    let dispatched = false;
    const sinceDispatch = await dispatchRecently(env);
    if (sinceDispatch < 180) {
      console.log("watchdog: dispatch skipped, one was sent " + sinceDispatch + "s ago");
      return;
    }
    // 420 s clears the 364 s worst boot - a cold pull inside a boot, since the pull alone is
    // 89 s - so a run younger than this can still be inside its own boot; the value is logged.
    const DISPATCH_AGE_S = Number(env.DISPATCH_AGE_SECONDS || "420");
    if (newestAge < DISPATCH_AGE_S) {
      console.log("watchdog: dispatch skipped, the newest run is " + newestAge
        + "s old, inside the " + DISPATCH_AGE_S + "s boot window");
      return;
    }
    const confirmLive = await sessionRuns(ghRepoApi, ghHeaders, 10);
    if (confirmLive.ok && activeSessions(confirmLive.runs).length > 0) {
      console.log("watchdog: dispatch skipped, a run appeared before dispatch");
      const st = await readOutage(ghHeaders);
      if (st.ok && st.state && st.state.since) await writeOutage(ghHeaders, { since: null, alerted: false }, st.sha);
      return;
    }
    dispatched = await dispatchSession(ghRepoApi, ghHeaders);
    if (dispatched) await markDispatch(env);
    console.log("tick: verdict=no_session dispatch=" + (dispatched ? "sent" : "FAILED"));
    console.log("watchdog: no active run, dispatch " + (dispatched ? "sent" : "FAILED"));

    // Alarm only when the self-heal is not working: either GitHub refused the dispatch, or
    // no session has been alive for 15 minutes since we first noticed. One alarm per outage,
    // in his own Telegram, because a dead bot that says nothing is the worst outcome.
    const now = Date.now();
    const { state, sha, ok } = await readOutage(ghHeaders);
    if (!ok) {
      console.log("watchdog: outage state unreadable, not alarming");
      return;
    }
    if (!state || !state.since) {
      await writeOutage(ghHeaders, { since: new Date(now).toISOString(), alerted: false }, sha);
      return;
    }
    const mins = Math.round((now - Date.parse(state.since)) / 60000);
    if (mins >= 15 && !state.alerted) {
      // The alarm is the one thing he reads. Confirm against a fresh run list before it goes:
      // the 85-minute alarm fired on a stale read while a session had been up for six minutes.
      const confirm = await sessionRuns(ghRepoApi, ghHeaders, 10);
      if (!confirm.ok || activeSessions(confirm.runs).length > 0) {
        console.log("watchdog: alarm suppressed, a run is up or the list is unreadable");
        await writeOutage(ghHeaders, { since: null, alerted: false }, sha);
        return;
      }
    }
    if (!dispatched || (mins >= 15 && !state.alerted)) {
      await alarm(tgBase, env,
        "⚠️ هيرمس مش شغال: مفيش جلسة حية من " + mins + " دقيقة" +
        (dispatched ? "، وحاولت أشغّل واحدة دلوقتي." : "، ومحاولة التشغيل نفسها فشلت.") +
        " البوت ممكن ما يردش لحد ما الجلسة تقوم.");
      console.log("watchdog: outage alarm sent after " + mins + " min");
      await writeOutage(ghHeaders, { since: state.since, alerted: true }, sha);
    }
  }
};
