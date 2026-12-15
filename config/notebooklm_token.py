#!/usr/bin/env python3
"""Print NOTEBOOKLM_ACCESS_TOKEN=<token> for Hermes's secrets.command helper.

Hermes runs the configured `secrets.command` once at startup and reads KEY=VALUE
lines from its stdout, so this mints a fresh Google access token for the Notebook
MCP server and prints exactly one line. Nothing is written to disk, and the token
is never printed anywhere else.

Inputs (already in the container environment from GitHub Secrets):
  NOTEBOOKLM_CLIENT_ID, NOTEBOOKLM_CLIENT_SECRET, NOTEBOOKLM_REFRESH_TOKEN

Exit codes: 0 with the line on stdout, 1 with a one-line reason on stderr.
"""
import json
import os
import sys
import urllib.parse
import urllib.request

TOKEN_URL = "https://oauth2.googleapis.com/token"


def main():
    cid = os.environ.get("NOTEBOOKLM_CLIENT_ID", "")
    secret = os.environ.get("NOTEBOOKLM_CLIENT_SECRET", "")
    refresh = os.environ.get("NOTEBOOKLM_REFRESH_TOKEN", "")
    if not (cid and secret and refresh):
        sys.stderr.write("notebooklm_token: NOTEBOOKLM_CLIENT_ID/SECRET/REFRESH_TOKEN absent\n")
        return 1
    data = urllib.parse.urlencode({
        "client_id": cid,
        "client_secret": secret,
        "refresh_token": refresh,
        "grant_type": "refresh_token",
    }).encode()
    req = urllib.request.Request(
        TOKEN_URL, data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            doc = json.loads(resp.read().decode() or "{}")
    except Exception as exc:
        # Never echo the request or the credential; the reason is enough.
        sys.stderr.write("notebooklm_token: refresh failed (%s)\n" % type(exc).__name__)
        return 1
    token = doc.get("access_token")
    if not token:
        sys.stderr.write("notebooklm_token: refresh returned no access_token\n")
        return 1
    sys.stdout.write("NOTEBOOKLM_ACCESS_TOKEN=%s\n" % token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
