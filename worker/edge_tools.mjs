// Edge tools: the small, bounded set of things the fast path may DO itself instead of
// handing the whole message to a session. Three actions only - a reminder, a note, and a
// question about the bot's own state - each matched by an explicit pattern, each answered in
// one line, each stored in KV under the chat that asked.
//
// The rules this file keeps:
//   * no free-form code, no file access, no external HTTP except the model, no money, and no
//     message to anyone but the owner's own chat;
//   * a request that does not match one of the three exactly is NOT handled here, so it falls
//     through to the session exactly as it does today;
//   * when the time is ambiguous the fast path asks one question and stores nothing, because a
//     reminder at the wrong hour is worse than one more question;
//   * everything it does is visible in the one line it replies with.
//
// Kept pure and dependency-free so every decision below is provable without a Worker runtime.

export const EDGE_TOOLS_VERSION = "edge-tools-1";
export const REMINDER_MIN_MS = 60 * 1000;
export const REMINDER_MAX_MS = 24 * 3600 * 1000;
export const STATE_FRESH_MS = 6 * 3600 * 1000;

const DIGITS = {
  "\u0660": "0", "\u0661": "1", "\u0662": "2", "\u0663": "3", "\u0664": "4",
  "\u0665": "5", "\u0666": "6", "\u0667": "7", "\u0668": "8", "\u0669": "9",
  "\u06f0": "0", "\u06f1": "1", "\u06f2": "2", "\u06f3": "3", "\u06f4": "4",
  "\u06f5": "5", "\u06f6": "6", "\u06f7": "7", "\u06f8": "8", "\u06f9": "9"
};

export function normalizeDigits(s) {
  return String(s == null ? "" : s).replace(/[\u0660-\u0669\u06f0-\u06f9]/g, ch => DIGITS[ch] || ch);
}

function clean(s) {
  return normalizeDigits(s).replace(/[\u200e\u200f]/g, "").replace(/\s+/g, " ").trim();
}

function stripTail(s) {
  return s.replace(/[\s.،,؟?!]+$/g, "").trim();
}

// --- classification ----------------------------------------------------------
// Each cue is anchored at the start and requires the cue word itself, so an ordinary sentence
// that happens to contain "ملاحظة" or "فكرني" in the middle is not hijacked.

// Show and cancel. Checked BEFORE the plain cues, because "امسح ملاحظة: ..." would otherwise
// look like a note being saved. A cancel that matches more than one entry cancels nothing and
// names the candidates, so a wrong match is visible in the one line that comes back.
const SHOW_REMINDERS = [
  /^(?:قولي|قولى|وريني|ورينى|اعرض|اعرضي|ايه|إيه|فين)\s*(?:ال)?تذكيرات(?:ي)?(?:\s+اللي\s+عندي)?$/,
  /^(?:ال)?تذكيرات(?:ي)?$/,
  /^(?:show|list|what\s+are)\s+(?:me\s+)?(?:my\s+)?reminders?$/i,
  /^(?:my\s+)?reminders?$/i
];
const SHOW_NOTES = [
  /^(?:قولي|قولى|وريني|ورينى|اعرض|اعرضي|ايه|إيه|فين)\s*(?:ال)?(?:ملاحظات|نوتس)(?:ي)?(?:\s+اللي\s+عندي)?$/,
  /^(?:ال)?ملاحظات(?:ي)?$/,
  /^(?:show|list|what\s+are)\s+(?:me\s+)?(?:my\s+)?notes?$/i,
  /^(?:my\s+)?notes?$/i
];
const CANCEL_REMINDER = /^(?:الغي|ألغي|الغى|امسح|امسحي|شيل|شيله|احذف|احذفي|cancel|delete|remove)\s+(?:تذكير|التذكير|reminder|the\s+reminder)(?=[\s:：]|$)[\s:：]*(.*)$/i;
const CANCEL_NOTE = /^(?:الغي|ألغي|الغى|امسح|امسحي|شيل|شيله|احذف|احذفي|cancel|delete|remove)\s+(?:ملاحظة|الملاحظة|ملاحظه|note|the\s+note)(?=[\s:：]|$)[\s:：]*(.*)$/i;

const NOTE_CUES = [
  /^(?:احفظ|احفظي|سجّل|سجل|سجلي|اكتب|اكتبي|خد|خدي)\s+(?:ملاحظة|ملاحظه|نوته|نوتة)(?=[\s:：\-\u2013]|$)[\s:：\-\u2013]*(.*)$/i,
  /^(?:ملاحظة|ملاحظه|note)\s*[:：]\s*(.+)$/i
];

const REMIND_CUES = [
  /^(?:فكرني|فكرنى|فكّرني|ذكرني|ذكرنى|نبهني|نبهنى|بلّغني|بلغني|بلغنى|remind me)(?=[\s:：,،\-\u2013]|$)[\s:：,，\-\u2013]*(.*)$/i
];

// State questions are matched as a WHOLE short message, never as a prefix: "فين وصلنا في
// المشروع" is a question about the work and must go to the session, not get an answer about
// which model served the last reply.
const STATE_EXACT = [
  /^(?:الحالة|الحاله|الوضع|status|state)$/i,
  /^(?:الحالة|الحاله|الوضع|status|state)\s+(?:ايه|إيه|عامل ايه|ايه الاخبار)$/i,
  /^البوت$/,
  /^البوت\s+(?:شغال|فايق|عايش|صاحي)$/,
  /^(?:انت|إنت)\s+(?:شغال|فايق|عايش|صاحي)$/,
  /^(?:الموديل|موديل)\s*(?:ايه|إيه)?$/,
  /^(?:اخر|آخر)\s+(?:رد|حاجة|حاجه)(?:\s+من الجلسة)?$/,
  /^(?:اخر|آخر)\s+(?:موديل|محرك|بروفايدر)$/,
  /^(?:اخر|آخر)\s+حاجة\s+عملتها$/,
  /^(?:اخر|آخر)\s+حاجه\s+عملتها$/
];

export function classifyAction(text) {
  const t = clean(text);
  if (!t || t.length > 600) return null;
  if (t.startsWith("/")) return null;
  const bare0 = stripTail(t);
  for (const re of SHOW_REMINDERS) if (re.test(bare0)) return { kind: "reminder_show", rest: "" };
  for (const re of SHOW_NOTES) if (re.test(bare0)) return { kind: "note_show", rest: "" };
  let cm = t.match(CANCEL_REMINDER);
  if (cm) return { kind: "reminder_cancel", rest: stripTail(cm[1] || "") };
  cm = t.match(CANCEL_NOTE);
  if (cm) return { kind: "note_cancel", rest: stripTail(cm[1] || "") };
  for (const re of NOTE_CUES) {
    const m = t.match(re);
    if (m && stripTail(m[1] || "")) return { kind: "note", rest: stripTail(m[1]) };
  }
  for (const re of REMIND_CUES) {
    const m = t.match(re);
    if (m) return { kind: "reminder", rest: stripTail(m[1] || "") };
  }
  const bare = stripTail(t);
  for (const re of STATE_EXACT) if (re.test(bare)) return { kind: "state", rest: "" };
  return null;
}

// --- Cairo wall clock --------------------------------------------------------
// Egypt runs DST from 00:00 local on the last Friday of April to 00:00 local on the Friday
// after the last Thursday of October. Reminders are resolved against that rule rather than a
// fixed offset, because a fixed +2 is wrong for half the year.

function lastWeekdayUTC(year, monthIndex, weekday) {
  const d = new Date(Date.UTC(year, monthIndex + 1, 0, 0, 0, 0));
  for (let i = 0; i < 7 && d.getUTCDay() !== weekday; i++) d.setUTCDate(d.getUTCDate() - 1);
  return d.getTime();
}

export function cairoOffsetMinutes(ms) {
  const t = Number(ms);
  if (!Number.isFinite(t)) return 120;   // never guess, and never walk an invalid date
  const y = new Date(t).getUTCFullYear();
  const start = lastWeekdayUTC(y, 3, 5) - 120 * 60000;          // 00:00 local, last Friday of April
  const end = lastWeekdayUTC(y, 9, 4) + 86400000 - 180 * 60000; // 00:00 local, Friday after the last Thursday of October
  return (t >= start && t < end) ? 180 : 120;
}

function localParts(ms, offMinutes) {
  const d = new Date(Number(ms) + offMinutes * 60000);
  return { y: d.getUTCFullYear(), mo: d.getUTCMonth(), d: d.getUTCDate(), h: d.getUTCHours(), mi: d.getUTCMinutes() };
}

export function formatLocal(ms) {
  const p = localParts(ms, cairoOffsetMinutes(ms));
  return String(p.h).padStart(2, "0") + ":" + String(p.mi).padStart(2, "0");
}

function resolveClock(now, dayOffset, hour, minute) {
  const off = cairoOffsetMinutes(now);
  const p = localParts(now, off);
  for (let add = dayOffset; add <= dayOffset + 2; add++) {
    for (const o of [cairoOffsetMinutes(now + add * 86400000), off]) {
      const cand = Date.UTC(p.y, p.mo, p.d + add, hour, minute) - o * 60000;
      if (cand <= now + 5000) continue;
      const back = localParts(cand, o);
      if (back.h === hour && back.mi === minute) return cand;
    }
  }
  return null;
}

// --- time parsing ------------------------------------------------------------
// Returns one of:
//   {ok:true,  atMs, matched, label}
//   {ok:false, ambiguous:true, question}          -> the fast path asks, stores nothing
//   {ok:false, ambiguous:false, reason}           -> not a reminder this path can keep

const ASK_WHEN = "هفكرك امتى؟ اكتب مثلاً: بعد 10 دقايق، أو الساعة 7 بالليل.";

export function parseWhen(raw, nowMs) {
  const t = clean(raw);
  const now = Number(nowMs) || Date.now();
  const ask = q => ({ ok: false, ambiguous: true, question: q, matched: "" });
  const done = (ms, matched, label) => ({ ok: true, atMs: ms, matched: matched, label: label });

  let m;
  if ((m = t.match(/بعد\s*ساعتين/)) || (m = t.match(/بعد\s*ساعتان/))) {
    return range(now + 2 * 3600000, m[0], "بعد ساعتين", now);
  }
  if ((m = t.match(/بعد\s*نص\s*ساعة/)) || (m = t.match(/بعد\s*نص\s*ساعه/)) || (m = t.match(/\bin\s+half\s+an?\s+hour\b/i))) {
    return range(now + 30 * 60000, m[0], "بعد نص ساعة", now);
  }
  if ((m = t.match(/بعد\s*ساعة(?!\s*\d)/)) || (m = t.match(/بعد\s*ساعه(?!\s*\d)/)) || (m = t.match(/\bin\s+an?\s+hour\b/i))) {
    return range(now + 3600000, m[0], "بعد ساعة", now);
  }
  if ((m = t.match(/(?:بعد|خلال|in)\s*(\d+)\s*(?:دقيقة|دقيقه|دقايق|دقائق|دقيقتين|min|mins|minute|minutes)(?=[\s.]|$)/i))) {
    const n = parseInt(m[1], 10);
    return range(now + n * 60000, m[0], "بعد " + n + " دقيقة", now);
  }
  if ((m = t.match(/(?:بعد|خلال|in)\s*(\d+)\s*(?:ساعة|ساعه|ساعات|hour|hours|hr|hrs)(?=[\s.]|$)/i))) {
    const n = parseInt(m[1], 10);
    return range(now + n * 3600000, m[0], "بعد " + n + " ساعة", now);
  }

  // Absolute clock time. Without an am/pm marker the hour is ambiguous and gets a question.
  const clock = t.match(/(?:الساعة|الساعه|\bat\b)\s*(\d{1,2})(?::(\d{1,2}))?\s*(ص|صباحا|صباح|الصبح|am|مساء|مساءا|بالليل|بعد الضهر|بعد الظهر|pm)?/i);
  if (clock) {
    let hour = parseInt(clock[1], 10);
    const minute = clock[2] === undefined ? 0 : parseInt(clock[2], 10);
    if (!(hour >= 0 && hour <= 23) || !(minute >= 0 && minute <= 59)) {
      return { ok: false, ambiguous: false, reason: "bad_clock" };
    }
    const marker = (clock[3] || "").toLowerCase();
    const pmWord = /^(مساء|مساءا|بالليل|بعد الضهر|بعد الظهر|pm)$/.test(marker);
    const amWord = /^(ص|صباحا|صباح|الصبح|am)$/.test(marker);
    let pm = pmWord, am = amWord;
    if (!pm && !am) {
      if (/بالليل|بعد الضهر|بعد الظهر/.test(t)) pm = true;
      else if (/الصبح|صباحا/.test(t)) am = true;
    }
    if (!pm && !am) {
      const shown = String(hour).padStart(2, "0") + (minute ? ":" + String(minute).padStart(2, "0") : "");
      return ask("الساعة " + shown + " الصبح ولا بالليل؟ اكتب: الساعة " + shown + " بالليل.");
    }
    if (hour > 12) { pm = true; am = false; }
    if (pm && hour < 12) hour += 12;
    if (pm && hour === 12) hour = 0;   // "12 بالليل" is midnight, not noon
    if (am && hour === 12) hour = 0;
    const dayOffset = /بكرة|بكره|tomorrow/i.test(t) ? 1 : 0;
    const at = resolveClock(now, dayOffset, hour, minute);
    if (!at) return { ok: false, ambiguous: false, reason: "unresolved_clock" };
    return range(at, clock[0], "الساعة " + formatLocal(at), now);
  }

  return ask(ASK_WHEN);
}

function range(atMs, matched, label, now) {
  const delta = atMs - now;
  if (delta < REMINDER_MIN_MS) return { ok: false, ambiguous: false, reason: "too_soon" };
  if (delta > REMINDER_MAX_MS) return { ok: false, ambiguous: false, reason: "too_far" };
  return { ok: true, atMs: atMs, matched: matched, label: label };
}

// --- what the user sees ------------------------------------------------------
export function reminderBody(rest, matched) {
  let body = clean(rest);
  if (matched) body = clean(body.replace(matched, " "));
  body = body.replace(/\s+/g, " ").trim();
  body = body.replace(/^(?:اني|إنى|إني)\s+/, "").replace(/^[:：,،\-\u2013]+\s*/, "").trim();
  if (!body) return "تذكير";
  return body.slice(0, 200);
}

export function reminderConfirm(when, nowMs) {
  const now = Number(nowMs) || Date.now();
  const p = localParts(when.atMs, cairoOffsetMinutes(when.atMs));
  const today = localParts(now, cairoOffsetMinutes(now));
  const dayWord = p.d !== today.d || p.mo !== today.mo ? "بكرة " : "";
  return "تمام، هفكرك " + dayWord + formatLocal(when.atMs) + " بتوقيت القاهرة. الفحص كل 5 دقايق، فممكن يتأخر لحد 5 دقايق."
    + " التذكير اتسجل: " + when.label + ".";
}

export function noteConfirm(count) {
  return "تمام، سجلت الملاحظة. عندك " + count + " ملاحظة محفوظة.";
}

// --- state answers -----------------------------------------------------------
// Facts published by the session itself (config/edge_state.py): the model that served the
// last turn and the day's ledger tally. No turns, no memory, no user text. When the facts are
// missing or older than the freshness window this returns fresh:false and the caller must NOT
// invent a status - the message then takes the normal path, which answers and says it is
// checking.
export function stateAnswer(state, nowMs) {
  const now = Number(nowMs) || Date.now();
  if (!state || typeof state !== "object") return { fresh: false, text: "" };
  const written = Number(state.written_at) * 1000;
  if (!Number.isFinite(written) || written <= 0) return { fresh: false, text: "" };
  const age = now - written;
  if (age < -60000 || age > STATE_FRESH_MS) return { fresh: false, text: "" };
  const s = state.last_served && typeof state.last_served === "object" ? state.last_served : {};
  const l = state.ledger && typeof state.ledger === "object" ? state.ledger : {};
  const parts = [];
  if (s.model) {
    let line = "آخر رد من الجلسة: " + s.model;
    if (s.provider) line += " عبر " + s.provider;
    if (s.fallback_from) line += " (بعد ما " + s.fallback_from + " فشل)";
    parts.push(line);
  } else {
    parts.push("الجلسة مبلغتش عن أي رد لسه");
  }
  if (Number(l.total) > 0) {
    const models = Array.isArray(l.models) ? l.models.slice(0, 3).map(x => x.model + " x" + x.n).join("، ") : "";
    parts.push("النهاردة: " + Number(l.total) + " رد" + (models ? " (" + models + ")" : ""));
  }
  parts.push("الأرقام دي مكتوبة من الجلسة " + agoText(age));
  return { fresh: true, text: parts.join(". ") + "." };
}

function agoText(ms) {
  const mins = Math.round(ms / 60000);
  if (mins < 1) return "دلوقتي";
  if (mins < 60) return "من " + mins + " دقيقة";
  const hours = Math.round(mins / 60);
  return "من " + hours + " ساعة";
}

// --- reminder selection ------------------------------------------------------
export function splitDue(list, nowMs) {
  const now = Number(nowMs) || Date.now();
  const arr = Array.isArray(list) ? list : [];
  const due = [], keep = [];
  for (const e of arr) {
    if (e && Number(e.at) <= now) due.push(e); else if (e) keep.push(e);
  }
  return { due: due, keep: keep };
}

// --- show and cancel ---------------------------------------------------------
// Both lists are rendered in one line, soonest-first for reminders and newest-first for notes,
// with the time each reminder is set for. A cancel names exactly what it removed; when the
// match is not unique it removes nothing and shows the candidates instead.

export function formatWhen(atMs, nowMs) {
  const now = Number(nowMs) || Date.now();
  const at = Number(atMs);
  const p = localParts(at, cairoOffsetMinutes(at));
  const today = localParts(now, cairoOffsetMinutes(now));
  const dayWord = (p.d !== today.d || p.mo !== today.mo) ? "بكرة " : "";
  return dayWord + formatLocal(at);
}

export function remindersList(entries, nowMs, cap = 5) {
  const arr = (Array.isArray(entries) ? entries : [])
    .filter(e => e && Number(e.at) > 0)
    .sort((a, b) => Number(a.at) - Number(b.at));
  if (!arr.length) return "مفيش تذكيرات عندك دلوقتي.";
  const shown = arr.slice(0, cap).map(e => "«" + String(e.text || "تذكير").slice(0, 60) + "» " + formatWhen(Number(e.at), nowMs));
  const more = arr.length > cap ? " و" + (arr.length - cap) + " كمان" : "";
  return "عندك " + arr.length + (arr.length === 1 ? " تذكير: " : " تذكيرات: ") + shown.join("، ") + more + ".";
}

export function notesList(entries, cap = 5) {
  const arr = (Array.isArray(entries) ? entries : []).filter(e => e && e.text).slice(-cap).reverse();
  if (!arr.length) return "مفيش ملاحظات محفوظة.";
  const shown = arr.map((e, i) => (i + 1) + ") " + dateShort(e.ts) + " " + String(e.text).slice(0, 80));
  return "آخر ملاحظاتك: " + shown.join("؛ ") + ".";
}

function dateShort(ms) {
  const t = Number(ms) || 0;
  const p = localParts(t, cairoOffsetMinutes(t));
  return String(p.d).padStart(2, "0") + "/" + String(p.mo + 1).padStart(2, "0");
}

// "المية" has to match a stored "مية": compare word by word with the Arabic article stripped
// and the diacritics dropped, so a small spelling difference does not cancel the wrong thing.
function normWords(text) {
  return clean(text)
    .toLowerCase()
    .replace(/[\u064b-\u0652\u0670\u0640]/g, "")
    .split(/[^0-9a-z\u0600-\u06ff]+/)
    .map(w => w.replace(/^ال/, "").replace(/^و/, ""))
    .filter(w => w.length > 1);
}

export function pickCancel(entries, term) {
  const arr = Array.isArray(entries) ? entries.filter(e => e) : [];
  const words = normWords(term);
  if (!words.length) return { ok: false, reason: arr.length === 1 ? "single" : (arr.length ? "many" : "none"), candidates: arr };
  const hits = arr.filter(e => {
    const hay = normWords(e.text || "");
    return words.some(w => hay.includes(w));
  });
  if (hits.length === 1) return { ok: true, entry: hits[0] };
  return { ok: false, reason: hits.length ? "many" : "none", candidates: hits.length ? hits : arr, term: clean(term) };
}

export function cancelDone(noun, entry, nowMs) {
  const when = entry && entry.at ? " كان معاد " + formatWhen(Number(entry.at), nowMs) : "";
  return "ألغيت " + noun + ": «" + String((entry && entry.text) || "").slice(0, 60) + "»" + when + ".";
}

export function cancelAmbiguous(noun, candidates, term, nowMs) {
  const arr = (Array.isArray(candidates) ? candidates : []).slice(0, 5);
  const shown = arr.map(e => "«" + String(e.text || "").slice(0, 40) + "»" + (e.at ? " " + formatWhen(Number(e.at), nowMs) : ""));
  const many = arr.length === 1 ? noun : noun + "ات";
  const head = term ? "في " + arr.length + " " + many + " فيهم «" + term + "»: " : "عندك " + arr.length + " " + many + ": ";
  return head + shown.join("، ") + ". ماألغيتش حاجة، اكتب اسم أوضح عشان ألغي الصح.";
}

export function cancelNone(noun, entries, term, nowMs) {
  const arr = (Array.isArray(entries) ? entries : []).filter(e => e).slice(0, 5);
  const head = term ? "مفيش " + noun + " فيه «" + term + "»." : "مفيش " + noun + " بالاسم ده.";
  if (!arr.length) return head + " ومفيش أي " + noun + " محفوظ دلوقتي.";
  const shown = arr.map(e => "«" + String(e.text || "").slice(0, 40) + "»" + (e.at ? " " + formatWhen(Number(e.at), nowMs) : ""));
  return head + " اللي عندك: " + shown.join("، ") + ".";
}
