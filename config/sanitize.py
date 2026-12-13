#!/usr/bin/env python3
"""Redact anything that looks like an API key/token from git-committed
memory files before every commit. Runs in the periodic save loop and in the
final archive step of hermes.yml."""
import os, re, glob

PATTERNS = [
    r"sk-[a-zA-Z0-9\-_]{20,}",                 # OpenAI / OpenRouter-style
    r"sk-or-[a-zA-Z0-9\-_]{20,}",              # OpenRouter
    r"AIza[0-9A-Za-z\-_]{30,}",                # Google / Gemini
    r"gsk_[a-zA-Z0-9]{20,}",                   # Groq
    r"ghp_[a-zA-Z0-9]{30,}",                   # GitHub PAT (classic)
    r"github_pat_[a-zA-Z0-9_]{30,}",           # GitHub PAT (fine-grained)
    r"sbp_[a-zA-Z0-9]{30,}",                   # Supabase
    r"fllm-[a-zA-Z0-9]{20,}",                  # Free-LLM router key
    r"hf_[a-zA-Z0-9]{20,}",                    # HuggingFace token
    r"nvapi-[a-zA-Z0-9\-_]{20,}",              # NVIDIA NIM API key
    r"\d{8,10}:[a-zA-Z0-9_-]{35}",             # Telegram bot token
]


def sanitize_file(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        new_content = content
        for pat in PATTERNS:
            new_content = re.sub(pat, "[REDACTED_SECRET]", new_content)
        if new_content != content:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new_content)
    except Exception:
        pass


def main():
    targets = (
        glob.glob(".hermes-memory/memories/**/*.md", recursive=True) +
        glob.glob(".hermes-memory/skills/**/*.md", recursive=True) +
        glob.glob("custom_skills/**/*.md", recursive=True) +
        glob.glob("knowledge/**/*.md", recursive=True)
    )
    for t in targets:
        if os.path.isfile(t):
            sanitize_file(t)


if __name__ == "__main__":
    main()
