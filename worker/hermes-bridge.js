// Hermes Smart Bridge — Cloudflare Worker
// Holds the Telegram webhook while the GitHub Actions session is asleep.
// On a message from the allowed chat: wakes Hermes via repository_dispatch,
// then deletes the webhook so the gateway's own polling takes over.
// The scheduled() watchdog re-arms the webhook whenever no run is active.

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

    const runsRes = await fetch(ghRepoApi + "/actions/runs?per_page=3", { headers: ghHeaders });
    const runsData = await runsRes.json();
    const activeRun = (runsData.workflow_runs || []).find(
      r => r.status === "in_progress" || r.status === "queued"
    );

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
    // Watchdog: if no Actions run is active, make sure the webhook is armed
    // so sleeping Hermes can still be woken by a Telegram message.
    const ghRepoApi = "https://api.github.com/repos/" + env.GITHUB_REPO;
    const ghHeaders = {
      "Authorization": "Bearer " + env.GITHUB_PAT,
      "Accept": "application/vnd.github+json",
      "User-Agent": "Hermes-Watchdog"
    };

    // Ask about the Hermes session workflow only. The old query read the latest 3 runs of the
    // whole repo, so a few "pages build and deployment" runs (every gh-pages push makes one)
    // pushed the live session out of the window, and a run held by the concurrency group has
    // status "pending", which was not counted. Both made this watchdog arm the webhook while a
    // session was polling, which kicked the gateway off Telegram every 5 minutes.
    // If GitHub cannot be read, do nothing: never arm the webhook on an error.
    const runsRes = await fetch(ghRepoApi + "/actions/workflows/hermes.yml/runs?per_page=10", { headers: ghHeaders });
    if (!runsRes.ok) {
      console.log("watchdog: could not read runs (HTTP " + runsRes.status + "), webhook left as it is");
      return;
    }
    const runsData = await runsRes.json();
    const activeRun = (runsData.workflow_runs || []).find(r => r.status !== "completed");

    if (activeRun) {
      console.log("watchdog: skip setWebhook, run " + activeRun.id + " is " + activeRun.status);
    } else if (env.WORKER_URL) {
      const tgBase = "https://api.telegram.org/bot" + env.TELEGRAM_TOKEN;
      await fetch(tgBase + "/setWebhook?url=" + env.WORKER_URL);
      console.log("watchdog: no active Hermes run, webhook armed");
    }
  }
};
