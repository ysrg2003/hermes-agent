#!/usr/bin/env python3
"""Style word -> prompt suffix map for the image tool.

The user says one word ("anime", "3d", "watercolour") and gets a usable prompt
without writing prompt engineering himself. Each entry is a suffix appended to
his subject; ALIASES lets the common synonyms land on the same entry.

Nothing here calls the network. image_build.py imports this map.
"""

STYLES = {
    "photo":      "professional photograph, natural light, 35mm, shallow depth of field, sharp detail",
    "photo-real": "ultra realistic photograph, golden hour, high dynamic range, crisp focus",
    "3d":         "3D render, soft studio lighting, octane render, subsurface scattering, clean background",
    "vector":     "flat vector illustration, bold geometric shapes, limited palette, clean lines, no gradients",
    "anime":      "anime style, cel shading, expressive line art, vibrant colors, studio quality key visual",
    "watercolor": "watercolour painting, wet-on-wet washes, visible paper grain, soft edges, muted palette",
    "pencil":     "pencil sketch, graphite on paper, cross hatching, hand drawn, monochrome",
    "pixel":      "pixel art, 32-bit palette, crisp pixels, isometric sprite look, retro game aesthetic",
    "poster":     "typographic poster design, bold layout, strong negative space, screen-print texture",
    "isometric":  "isometric illustration, 30 degree view, miniature diorama, soft shadows, clean vector edges",
    "oil":        "oil painting, thick impasto brush strokes, canvas texture, classical composition",
    "cyberpunk":  "cyberpunk, neon rim light, rain-slick surfaces, high contrast, teal and magenta palette",
    "minimal":    "minimalist design, single subject, lots of negative space, soft neutral palette",
    "comic":      "comic book art, bold ink outlines, halftone shading, dynamic composition",
}

ALIASES = {
    "realistic": "photo", "photograph": "photo", "photographic": "photo", "real": "photo",
    "flat": "vector", "flat-vector": "vector", "illustration": "vector", "logo": "vector",
    "cartoon": "anime", "manga": "anime", "animation": "anime",
    "sketch": "pencil", "drawing": "pencil", "hand-drawn": "pencil", "line-art": "pencil",
    "pixelart": "pixel", "pixel-art": "pixel", "8bit": "pixel", "8-bit": "pixel",
    "typographic": "poster", "typography": "poster", "graphic": "poster",
    "3d-render": "3d", "render": "3d", "cgi": "3d",
    "watercolour": "watercolor", "painting": "oil", "painted": "oil",
    "neon": "cyberpunk", "sci-fi": "cyberpunk", "scifi": "cyberpunk",
    "simple": "minimal", "clean": "minimal", "minimalist": "minimal",
    "comics": "comic", "halftone": "comic",
}


def resolve(word):
    """Return the canonical style key for a word the user typed, or None."""
    s = (word or "").strip().lower().replace("_", "-")
    s = ALIASES.get(s, s)
    return s if s in STYLES else None


def build_prompt(subject, style_key):
    """Subject + the style's suffix. One prompt per image, printed for the user."""
    subj = (subject or "").strip().rstrip(".")
    return "%s, %s" % (subj, STYLES[style_key])


def known():
    return sorted(STYLES)
