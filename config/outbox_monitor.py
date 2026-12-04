"""Outbox delivery + shutdown monitor for the live Hermes session.

Runs beside the gateway: delivers files dropped in outbox/, watches for the
stop/relay signals and for the container dying. Moved out of hermes.yml
because GitHub caps a single run script at ~21,000 parsed characters.
"""
import os, time, glob, subprocess

token = os.environ["TELEGRAM_TOKEN"]
chat_ids = [c.strip() for c in os.environ["CHAT_ID"].split(",") if c.strip()]
tg_api = f"https://api.telegram.org/bot{token}"
start_time = time.time()
max_duration = 340 * 60

while (time.time() - start_time) < max_duration:
    for filepath in sorted(glob.glob("outbox/*")):
        name = os.path.basename(filepath)
        if os.path.isfile(filepath) and not name.startswith("."):
            for cid in chat_ids:
                subprocess.run(["curl", "-s", "-X", "POST", f"{tg_api}/sendDocument",
                                "-F", f"chat_id={cid}", "-F", f"document=@{filepath}"])
            os.remove(filepath)

    if os.path.exists("outbox/.stop_signal"):
        os.remove("outbox/.stop_signal")
        with open("/tmp/user_stopped", "w") as f:
            f.write("1")
        break

    # Bot-initiated relay: the gateway catches SIGTERM and hangs in
    # drain, so the bot must NOT kill it. It writes .relay_now
    # (with .keep_alive) and this monitor force-stops the container.
    if os.path.exists("outbox/.relay_now"):
        os.remove("outbox/.relay_now")
        break

    insp = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", "hermes-live"],
        capture_output=True, text=True)
    if insp.returncode != 0:
        # Container not created yet (image pull/startup) - keep
        # waiting, but not forever: 20 min startup grace.
        if time.time() - start_time > 1200:
            break
    elif insp.stdout.strip() != "true":
        # Container existed and exited on its own.
        break

    time.sleep(3)
