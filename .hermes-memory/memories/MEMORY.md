User requested heartbeat and task resume after 10+ minutes of no progress. Sent immediate acknowledgment and checking for ready result files.
§
The Git repository is at /opt/data/workspace (has .git), not /opt/data. Project scripts project_notebook.py and project_repo.py live at /opt/data/workspace/config/.
§
NotebookLM API does not support deleting notebooks — DELETE /v1/{notebookId} returns 501 UNIMPLEMENTED; orphaned notebooks persist on the cloud and cannot be removed via API.
§
GitHub repo deletion via API works with HERMES_VAULT_PAT (DELETE /repos/{owner}/{repo} returns 204).
§
Browser/CDP session is not connected in this session; cannot use browser tools for web UI deletions (e.g., notebooklm.google.com).
§
NotebookLM OAuth env vars exist (NOTEBOOKLM_CLIENT_ID, NOTEBOOKLM_CLIENT_SECRET, NOTEBOOKLM_REFRESH_TOKEN, NOTEBOOKLM_PROJECT_ID) but the API lacks a delete endpoint.
§
Orphaned notebook notebooks/aa9dbe98-cb7d-4c12-99a9-105a0f6f3950 (deleted centum-landing project) remains on NotebookLM cloud and cannot be deleted via available tools.
§
Onboarding path for manual Google login: /opt/data/workspace/config/onboarding_browser.sh starts Xvfb (:99), x11vnc (5900), websockify/noVNC (6080), headful Chromium with shared profile /opt/data/browser-profile opened on accounts.google.com/signin, and a cloudflared tunnel to http://localhost:6080. CDP on port 9222 is headless Chromium and does NOT expose its JSON API via cloudflared HTTP tunnel — use port 6080/noVNC for manual browser access. trycloudflare tunnels are ephemeral per session.