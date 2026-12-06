// Hermes Smart Bridge — Cloudflare Worker
// Holds the Telegram webhook while the GitHub Actions session is asleep.
// On a message from the allowed chat: wakes Hermes via repository_dispatch,
// then deletes the webhook so the gateway's own polling takes over.
// The scheduled() watchdog re-arms the webhook whenever no run is active.

// 2026-12-06: this file must never cancel a hermes.yml run again. On 2026-12-06 it
// cancelled a live session at 01:30Z and the bot was dark for 4.5 hours, silently. The
// watchdog only ever ADDS now: it keeps the webhook armed for the cold-start path and it
// starts a session when none is active. Both are idempotent and cannot kill anything.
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
    const r = await fetch(VAULT_API + OUTAGE_PATH, { headers: ghHeaders });
    if (!r.ok) return { state: {}, sha: null };
    const j = await r.json();
    const txt = atob((j.content || "").replace(/\n/g, ""));
    return { state: JSON.parse(txt || "{}"), sha: j.sha };
  } catch (e) {
    return { state: {}, sha: null };
  }
}

async function writeOutage(ghHeaders, state, sha) {
  try {
    const body = { message: "watchdog: outage state", content: btoa(JSON.stringify(state)) };
    if (sha) body.sha = sha;
    await fetch(VAULT_API + OUTAGE_PATH, { method: "PUT", headers: ghHeaders, body: JSON.stringify(body) });
  } catch (e) { /* state is best effort, never a reason to skip the dispatch */ }
}

async function dispatchSession(ghRepoApi, ghHeaders) {
  try {
    const r = await fetch(ghRepoApi + "/dispatches", {
      method: "POST",
      headers: ghHeaders,
      body: JSON.stringify({ event_type: "wake_hermes", client_payload: { initial_prompt: "", reason: "watchdog_no_session" } })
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

    // Same scoped query as the watchdog: only the session workflow, and any status other
    // than "completed" counts as active (a run held by the concurrency group sits at
    // "pending", and the repo-wide last-3 window hid the live session behind pages builds).
    const runsRes = await fetch(ghRepoApi + "/actions/workflows/hermes.yml/runs?per_page=5", { headers: ghHeaders });
    const runsData = runsRes.ok ? await runsRes.json() : {};
    const activeRun = (runsData.workflow_runs || []).find(r => r.status !== "completed");

    if (activeRun) {
      // Session already starting: the gateway will pick the message up from
      // Telegram's pending queue on cold boot.
      await fetch(tgBase + "/sendMessage", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          chat_id: message.chat.id,
          text: "⏳ خادم Hermes قيد الإقلاع بالفعل... انتظر لحظات وسأرد عليك تلقائياً."
        })
      });
      return new Response("OK");
    }

    await fetch(tgBase + "/sendMessage", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        chat_id: message.chat.id,
        text: "🌅 جاري إيقاظ خادم Hermes... وصلت رسالتك وسأنفذها فور الإقلاع."
      })
    });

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

    const firstText = message.text || "(رسالة صوتية أو مرفق)";
    await fetch(ghRepoApi + "/dispatches", {
      method: "POST",
      headers: ghHeaders,
      body: JSON.stringify({
        event_type: "wake_hermes",
        client_payload: { initial_prompt: firstText, reason: "user_message" }
      })
    });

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

    // Only the session workflow matters here: a run held by the concurrency group sits at
    // "pending", and the repo-wide last-3 window used to hide the live session behind pages
    // builds, which is what made this watchdog act on a session that was up.
    const runsRes = await fetch(ghRepoApi + "/actions/workflows/hermes.yml/runs?per_page=10", { headers: ghHeaders });
    if (!runsRes.ok) {
      console.log("watchdog: could not read runs (HTTP " + runsRes.status + "), doing nothing");
      return;
    }
    const runsData = await runsRes.json();
    const activeRun = (runsData.workflow_runs || []).find(r => r.status !== "completed");

    if (activeRun) {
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
      console.log("watchdog: PAUSED set by /stop, not dispatching");
      return;
    }

    const dispatched = await dispatchSession(ghRepoApi, ghHeaders);
    console.log("watchdog: no active run, dispatch " + (dispatched ? "sent" : "FAILED"));

    // Alarm only when the self-heal is not working: either GitHub refused the dispatch, or
    // no session has been alive for 15 minutes since we first noticed. One alarm per outage,
    // in his own Telegram, because a dead bot that says nothing is the worst outcome.
    const now = Date.now();
    const { state, sha } = await readOutage(ghHeaders);
    if (!state || !state.since) {
      await writeOutage(ghHeaders, { since: new Date(now).toISOString(), alerted: false }, sha);
      return;
    }
    const mins = Math.round((now - Date.parse(state.since)) / 60000);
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
