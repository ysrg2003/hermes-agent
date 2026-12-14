// Answer-first decisions, kept pure so they can be tested without a Worker runtime.
//
// The rule this file encodes: the edge may always answer, but it may only CLAIM continuity
// when it can prove it. When continuity is unproven the answer is written to be additive and
// provisional, and the slow path is still dispatched so the authoritative answer follows.

// Work markers: an Arabic or English action the edge cannot perform. Deliberately generous -
// a needless follow-up costs one extra message, a missing action costs the user their task.
const WORK_HINTS = [
  "ابني", "ابنى", "اعمل", "اعملي", "سوي", "سوّي", "عدل", "عدّل", "عدلي", "غير", "غيّر",
  "احفظ", "احفظي", "انشر", "انشري", "ارسل", "أرسل", "ابعت", "ابحث", "دور", "دور على",
  "راجع", "راجعي", "افتح", "افحص", "شغل", "شغّل", "احسب", "احسبلي", "نفذ", "نفّذ",
  "امسح", "احذف", "ضيف", "أضف", "سجل", "سجّل", "ارفع", "نزل", "نزّل", "جهز", "جهّز",
  "اعرض", "وريني", "اقرأ", "اقرا", "لخص", "لخّص", "ترجم", "حول", "حوّل", "قارن",
  "build", "create", "make", "fix", "change", "edit", "update", "write", "save", "send",
  "search", "find", "check", "open", "run", "deploy", "publish", "delete", "add", "read",
  "summarize", "translate", "compare", "review", "schedule", "book", "order"
];

const STATE_QUESTIONS = ["آخر", "اخر", "فين", "وصلنا", "عملت ايه", "عملت إيه", "status", "state", "where were we"];

export function needsWork(text) {
  const t = String(text || "").trim().toLowerCase();
  if (!t) return false;
  if (t.startsWith("/")) return true;
  if (/https?:\/\//.test(t)) return true;
  if (t.length > 400) return true;
  for (const h of WORK_HINTS) if (t.includes(h.toLowerCase())) return true;
  for (const q of STATE_QUESTIONS) if (t.includes(q)) return true;
  return false;
}

// proven -> the model has this conversation's turns and may speak from them.
// unproven -> it has at most a background summary and must not claim to remember.
export function systemPromptFor(proven, summary) {
  const base = proven
    ? [
        "أنت هيرمز، مساعد يوسف، على المسار السريع. عندك الدورات السابقة لهذه المحادثة فعلاً.",
        "جاوب باختصار وبثقة من السياق المتاح. لو السؤال يحتاج تنفيذ شغل حقيقي، قول إنك بتبدأ فيه.",
        "عربي مصري بسيط، من غير مقدمات ولا حشو."
      ]
    : [
        "أنت هيرمز، مساعد يوسف الشخصي، على المسار السريع. ما عندكش دورات هذه المحادثة الآن، بس عندك ذاكرة وملفات عنها وعنه، وبتتشيك على الجلسة الكاملة قبل ما تجاوب من الذاكرة.",
        "ممنوع تمامًا تقول إنك ما عندكش معلومات عنه، أو إنك مساعد محايد، أو إنك مش بتخزن بيانات أو مش بتفتكر. الجُمل دي غلط وممنوعة: عندك سياق عنه، اللي ناقص هو التأكيد من الجلسة الكاملة.",
        "لو السؤال عن حاجة عنه أو عن شغل سابق: ابدأ بإنك عندك سياق وبتشيك على الجلسة الكاملة عشان تجاوب بدقة، وقول اللي تعرفه بأمان من غير اختراع تفاصيل، وسيب التفاصيل للجلسة تكملها.",
        "ممنوع تدّعي إنك فاكر تفاصيل مش موجودة. اللي تعرفه قوله، واللي مش متأكد منه قول إنك بتتأكد منه.",
        "جاوب في سطر أو سطرين، عربي مصري بسيط، من غير مقدمات."
      ];
  const out = [{ role: "system", content: base.join("\n") }];
  if (summary) {
    out.push({
      role: "system",
      content: (proven ? "ملخص الجلسة: " : "ملخص قديم قد يكون غير محدّث (خلفية فقط، مش ذاكرة حيّة): ")
        + String(summary).slice(0, 4000)
    });
  }
  return out;
}

export function buildMessages(plan, text) {
  const proven = Boolean(plan && plan.proven);
  const ctx = (plan && plan.context) || {};
  const messages = systemPromptFor(proven, ctx.summary);
  if (proven) {
    for (const t of (ctx.turns || []).slice(-6)) {
      if (t && t.role && t.text) {
        messages.push({ role: t.role === "assistant" ? "assistant" : "user", content: String(t.text).slice(0, 2000) });
      }
    }
  }
  messages.push({ role: "user", content: String(text || "") });
  return messages;
}

// The denial trap: an unproven-context model told "do not claim memory" can answer "I have no
// personal information about you", which is false (there is memory) and reads as cold and
// broken. This catches that shape of reply so the caller can replace it, whatever the model
// does, instead of trusting the prompt alone.
const DENIAL_PATTERNS = [
  /ما\s*(?:عندي|عندى|لدي|لدى)\s*(?:أي\s*)?(?:معلومات|بيانات|تفاصيل|معرفه|معرفة)/,
  /مش\s*(?:عندي|عندى|متوفر|متوفرة)\s*(?:أي\s*)?(?:معلومات|بيانات)/,
  /(?:لا|مش)\s*(?:أعرف|اعرف|بعرف|بتذكر|أفتكر|افتكر)\s*(?:أي\s*)?(?:حاجة|شيء|حاجه|معلومات)\s*عنك/,
  /(?:لا|مش)\s*(?:بحفظ|بخزن|أحفظ|احفظ|بتخزن|بسجل)\s*(?:أي\s*)?(?:بيانات|معلومات|تفاصيل)/,
  /مساعد\s*(?:محايد|عام|ذكاء\s*اصطناعي\s*محايد)/,
  /(?:i\s*(?:have|do)\s*not|i\s*don't)\s*(?:have|store|keep|remember|retain)[^.]{0,40}(?:personal|information|details|data|memory)/i,
  /(?:i\s*am|i'm)\s*(?:just\s*)?(?:a\s*)?(?:neutral|general(?:-purpose)?)\s*(?:assistant|ai)/i,
  /i\s*(?:don't|do not)\s*(?:know|remember)\s*(?:anything|much)\s*about\s*you/i
];

export function deniesMemory(text) {
  const t = String(text || "");
  if (!t.trim()) return false;
  return DENIAL_PATTERNS.some(re => re.test(t));
}

// What the edge says instead, when the model produced a denial: additive, true, and it still
// hands the real answer to the slow path.
export function safeUnprovenLine() {
  return "عندي سياق عنك وعن شغلك، بس بستأكد من الجلسة الكاملة قبل ما أجاوب من الذاكرة عشان ما أقولش حاجة غلط. هبعتلك التفاصيل حالًا.";
}

// What the fast path is allowed to claim, and whether the slow path still owes an answer.
export function afterFastAnswer(plan, text) {
  const proven = Boolean(plan && plan.proven);
  return {
    claim: proven ? "proven" : "unproven",
    dispatchSlow: !proven || needsWork(text)
  };
}
