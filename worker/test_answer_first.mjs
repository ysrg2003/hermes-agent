// Offline proofs for the answer-first decisions. Run: node worker/test_answer_first.mjs
import { needsWork, buildMessages, afterFastAnswer, systemPromptFor } from "./answer_first.mjs";

let fails = 0;
const check = (name, cond, detail) => {
  console.log((cond ? "PASS " : "FAIL ") + name + (cond ? "" : " " + JSON.stringify(detail)));
  if (!cond) fails++;
};

// --- work classifier ---------------------------------------------------------
check("plain greeting is chat, not work", needsWork("ازيك") === false);
check("plain question about the weather is chat", needsWork("الجو عندنا النهاردة عامل ايه") === false);
check("an Arabic imperative is work", needsWork("ابني لي صفحة هبوط") === true);
check("an English imperative is work", needsWork("please deploy the page") === true);
check("a URL is work", needsWork("شوف https://example.com ده") === true);
check("a slash command is work", needsWork("/status") === true);
check("a state question is work", needsWork("فين وصلنا في المشروع") === true);
check("a long message is work", needsWork("كلمة ".repeat(120)) === true);
check("empty is not work", needsWork("") === false);

// --- claim level -------------------------------------------------------------
const proven = afterFastAnswer({ proven: true, context: {} }, "ازيك");
check("proven chat claims continuity and owes no follow-up", proven.claim === "proven" && proven.dispatchSlow === false, proven);
const provenWork = afterFastAnswer({ proven: true, context: {} }, "ابني صفحة");
check("proven work still dispatches the slow path", provenWork.dispatchSlow === true, provenWork);
const unprovenChat = afterFastAnswer({ proven: false, context: {} }, "ازيك");
check("unproven chat must not claim continuity and still dispatches", unprovenChat.claim === "unproven" && unprovenChat.dispatchSlow === true, unprovenChat);

// --- prompts -----------------------------------------------------------------
const p = systemPromptFor(true, "ملخص").map(m => m.content).join("\n");
check("proven prompt tells the model it has the turns", p.includes("عندك الدورات السابقة"), p.slice(0, 80));
check("proven prompt labels the summary plainly", p.includes("ملخص الجلسة"), p);
const u = systemPromptFor(false, "ملخص قديم").map(m => m.content).join("\n");
check("unproven prompt forbids claiming memory", u.includes("ممنوع تدّعي"), u.slice(0, 120));
check("unproven prompt marks the summary as possibly stale", u.includes("غير محدّث"), u);

// --- messages ----------------------------------------------------------------
const msgs = buildMessages({ proven: true, context: { summary: "S", turns: [{ role: "user", text: "a" }, { role: "assistant", text: "b" }] } }, "سؤال");
check("proven messages carry the turns", msgs.some(m => m.content === "a") && msgs.some(m => m.content === "b"), msgs.length);
check("the last message is the user's text", msgs[msgs.length - 1].content === "سؤال");
const un = buildMessages({ proven: false, context: { summary: "S", turns: [{ role: "user", text: "secret-old-turn" }] } }, "سؤال");
check("unproven messages never include stale turns", !un.some(m => m.content === "secret-old-turn"), un.map(m => m.content.slice(0, 20)));
check("unproven messages still carry the summary as background", un.some(m => m.content.includes("S")));

console.log(fails ? "\n" + fails + " FAILED" : "\nall cases pass");
process.exit(fails ? 1 : 0);
