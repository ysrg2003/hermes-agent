#!/usr/bin/env python3
"""Language-aware outbound script guard for messages to the owner.

Rule (owner via main, 2026-12-04): reply in the language he wrote in, and never
emit characters from a script that language does not use. A name is Arabic
script, or Arabic with the original in parentheses - أوبن إيه آي (OpenAI).

This module is the MECHANISM behind that rule. A rule with no call site is not
a rule (learning log 14): config/message_filter.py has existed for a day and
nothing ever called it, so drifted text kept reaching him. This file is
written to be called from the send path - see install().

Design:
- protect() hides URLs, inline code, fenced code and parenthesised segments
  (the "original in parentheses" case) before filtering and restores them
  afterwards, so cleaning never breaks a link, a code snippet or a name.
- filter_text() keeps the message's own script plus Latin, digits, common
  punctuation and whitespace; drops every other script (CJK, Cyrillic, Greek,
  Devanagari, Hangul, ...) and drops Latin runs glued inside a word of the
  message's script, which is the "random Latin letters inside an Arabic word"
  failure.
- clean() is the one entry point a caller needs. It is idempotent and cheap.
"""
import re

ARABIC = re.compile(r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]')
LATIN = re.compile(r'[A-Za-z\u00C0-\u024F]')
# scripts that never belong in an Arabic or English reply
FOREIGN = re.compile(
    r'[\u0370-\u03FF'      # Greek
    r'\u0400-\u04FF'       # Cyrillic
    r'\u0590-\u05FF'       # Hebrew
    r'\u0900-\u097F'       # Devanagari
    r'\u0E00-\u0E7F'       # Thai
    r'\u1100-\u11FF\u3130-\u318F\uAC00-\uD7AF'  # Hangul
    r'\u3040-\u30FF'       # Hiragana / Katakana
    r'\u4E00-\u9FFF\u3400-\u4DBF\uF900-\uFAFF'  # CJK
    r'\uFF00-\uFFEF'       # fullwidth forms
    r']')
KEEP = set('.,!?;:()[]{}<>"\'`-–—_+=/%$#@&*\\|~^ \t\n\r')
URL_RE = re.compile(r'https?://[^\s<>"\']+', re.IGNORECASE)
CODE_RE = re.compile(r'```[\s\S]*?```|`[^`\n]+`')
PAREN_RE = re.compile(r'\([^()\n]{1,60}\)')
WORD_AR = re.compile(r'[\u0600-\u06FF]+')
WORD_LAT = re.compile(r'[A-Za-z][A-Za-z0-9._-]*')


def detect_language(text):
    """'ar' when the message carries Arabic script, otherwise 'latin'."""
    return 'ar' if ARABIC.search(text or '') else 'latin'


def _protect(text):
    slots = []

    def stash(m):
        slots.append(m.group(0))
        return f'\x00{len(slots) - 1}\x00'

    for rx in (CODE_RE, URL_RE, PAREN_RE):
        text = rx.sub(stash, text)
    return text, slots


def _restore(text, slots):
    for i, value in enumerate(slots):
        text = text.replace(f'\x00{i}\x00', value)
    return text


def _strip_foreign(text, lang):
    out = []
    for ch in text:
        if ch in '\x00' or ch.isspace() or ch.isdigit() or ch in KEEP:
            out.append(ch)
        elif FOREIGN.match(ch):
            continue
        elif ARABIC.match(ch):
            out.append(ch)
        elif LATIN.match(ch):
            out.append(ch)
        else:
            # symbols and oddities that are neither script nor punctuation
            out.append(ch)
    text = ''.join(out)
    if lang == 'ar':
        # Latin glued straight into an Arabic word (e.g. "sbnniها") is drift.
        text = re.sub(r'([\u0600-\u06FF])[A-Za-z]+', r'\1', text)
        text = re.sub(r'[A-Za-z]+([\u0600-\u06FF])', r'\1', text)
    return text


# Brands and technical terms that legitimately appear as bare Latin words
# inside an Arabic sentence. Anything else in lowercase that is long enough to
# be a foreign word is drift and gets dropped.
ALLOW = {
    'github', 'git', 'npm', 'api', 'html', 'css', 'js', 'json', 'yaml', 'sql',
    'http', 'https', 'url', 'seo', 'psb', 'psi', 'vercel', 'netlify', 'cloudflare',
    'docker', 'linux', 'python', 'node', 'react', 'nextjs', 'openai', 'gemini',
    'claude', 'llama', 'qwen', 'groq', 'cohere', 'mistral', 'nvidia', 'telegram',
    'whatsapp', 'gmail', 'drive', 'notion', 'notebooklm', 'blogger', 'pagespeed',
    'chrome', 'firefox', 'android', 'ios', 'macos', 'windows', 'ubuntu', 'bash',
    'curl', 'gitignore', 'readme', 'markdown', 'pdf', 'png', 'svg', 'csv',
    'centum', 'solancer', 'payhip', 'gumroad', 'stripe', 'huggingface', 'replit',
}


def _strip_latin_in_arabic(text):
    """In an Arabic message, keep Latin that stands as a name, brand, term,
    acronym or token; drop a bare lowercase foreign word (the Norwegian
    "gjennom" class of drift). Capitalised words, acronyms, anything with a
    digit, dot, dash or underscore, and whitelisted terms all survive."""
    def repl(m):
        word = m.group(0)
        low = word.lower()
        if low in ALLOW:
            return word
        if word[0].isupper() or any(c.isdigit() for c in word) or any(c in '._-' for c in word):
            return word
        if len(word) > 4 and word.islower() and word.isalpha():
            return ''
        return word
    # a path or filename is one token (config/system_prompt.md), never a
    # foreign word: keep any token carrying '/', '.' or '-'
    return re.sub(r'[A-Za-z][A-Za-z0-9._/-]*', repl, text)


def clean(text):
    """Return text safe to send: same language, no foreign scripts."""
    if not text:
        return text
    lang = detect_language(text)
    protected, slots = _protect(text)
    cleaned = _strip_foreign(protected, lang)
    cleaned = _strip_latin_in_arabic(cleaned) if lang == 'ar' else cleaned
    return _restore(cleaned, slots)


def install():
    """Wire clean() into the gateway's outbound send, defensively.

    Called from sitecustomize so it applies to the gateway process without
    patching upstream source. Any failure leaves the process untouched: a guard
    that breaks message delivery is worse than a leak.
    """
    import importlib
    import logging

    log = logging.getLogger('outbound_guard')
    candidates = [
        ('hermes.gateway.telegram', 'send_message'),
        ('hermes.gateway.telegram', 'send_text'),
        ('hermes.gateway.base', 'send_message'),
        ('hermes.gateway', 'send_message'),
    ]
    for mod_name, attr in candidates:
        try:
            mod = importlib.import_module(mod_name)
        except Exception:
            continue
        fn = getattr(mod, attr, None)
        if fn is None or getattr(fn, '_outbound_guarded', False):
            continue
        try:
            if hasattr(fn, '__call__') and getattr(fn, '__code__', None) is not None:
                def wrapper(*args, **kwargs):
                    try:
                        if 'text' in kwargs and isinstance(kwargs['text'], str):
                            kwargs['text'] = clean(kwargs['text'])
                        else:
                            args = tuple(clean(a) if isinstance(a, str) and len(a) > 12 else a for a in args)
                    except Exception:
                        log.warning('outbound_guard: clean failed, sending as-is')
                    return fn(*args, **kwargs)
                wrapper._outbound_guarded = True
                setattr(mod, attr, wrapper)
                log.info('outbound_guard: patched %s.%s', mod_name, attr)
                return True
        except Exception:
            log.warning('outbound_guard: could not patch %s.%s', mod_name, attr)
    log.info('outbound_guard: no patch target found; guard inactive')
    return False


if __name__ == '__main__':
    import sys
    data = sys.stdin.read()
    sys.stdout.write(clean(data))
