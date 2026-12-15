#!/usr/bin/env python3
"""Check one taste canvas: python3 taste_check.py taste/<slug>/index.html

Prints `TASTE CHECK: ok (<n> pieces, <m> values, <k> rules)` and exits 0, or
one `- <problem>` line per problem and exits 1. Exit 2 on usage. Stdlib only,
deterministic, no network; it runs under the system Python 3.9.
"""
import os
import re
import sys

MAX_BYTES = 512 * 1024
SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
NAMED = ("Palette", "Fonts", "Type scale", "Signature", "Layout",
         "Application", "Motion", "Source")
COMMENT_RE = re.compile(r"<!--(.*?)-->", re.S)
SCRIPT_RE = re.compile(r"<script\b.*?</script>", re.S | re.I)
TEMPLATE_RE = re.compile(r"<template\b([^>]*)>(.*?)</template>", re.S | re.I)
STYLE_RE = re.compile(r"<style\b[^>]*>(.*?)</style>", re.S | re.I)
LABEL_RE = re.compile(r"^\s*(Feels|Rules|Swaps|Avoid):\s*(.*)$")
NUMBERED_RE = re.compile(r"^\s*\d+\.\s+(.*\S)\s*$")


def attr(tag, name):
    m = re.search(r"(?:^|\s)" + re.escape(name) + r"\s*=\s*\"([^\"]*)\"", tag)
    if not m:
        m = re.search(r"(?:^|\s)" + re.escape(name) + r"\s*=\s*'([^']*)'", tag)
    return m.group(1) if m else None


def header_blocks(comment):
    """Label -> list of the lines under it, up to the next label."""
    blocks = {}
    current = None
    for line in comment.splitlines():
        m = LABEL_RE.match(line)
        if m:
            current = m.group(1)
            blocks[current] = [m.group(2)]
        elif current is not None:
            blocks[current].append(line)
    return blocks


def check_header(page, first_template, problems):
    before = page[:first_template] if first_template >= 0 else page
    comments = [c for c in COMMENT_RE.findall(before)]
    if not comments:
        problems.append("no header comment before the first <template")
        return 0
    chosen = next((c for c in comments if "Feels:" in c), comments[0])
    blocks = header_blocks(chosen)
    feels = blocks.get("Feels")
    if feels is None or not feels[0].strip():
        problems.append("the header has no Feels: line")
    else:
        extra = [ln for ln in feels[1:] if ln.strip()]
        if extra:
            problems.append("Feels: runs over more than one line")
    rules = []
    if "Rules" not in blocks:
        problems.append("the header has no Rules: block")
    else:
        for ln in blocks["Rules"][1:]:
            m = NUMBERED_RE.match(ln)
            if m:
                rules.append(m.group(1))
        if len(rules) < 3:
            problems.append("Rules: has %d numbered rules, needs 3 to 6" % len(rules))
        elif len(rules) > 6:
            problems.append("Rules: has %d numbered rules, needs 3 to 6" % len(rules))
        for i, rule in enumerate(rules, 1):
            if len(rule) > 130:
                problems.append("rule %d is %d characters, the limit is 130" % (i, len(rule)))
    for label in ("Swaps", "Avoid"):
        got = blocks.get(label)
        if got is None or not "".join(got).strip():
            problems.append("the header has no %s: line" % label)
    return len(rules)


def root_values(page_wo_templates, problems):
    taste = 0
    seen = False
    for css in STYLE_RE.findall(page_wo_templates):
        for m in re.finditer(r":root\s*\{([^}]*)\}", css):
            seen = True
            for name in re.findall(r"(--[A-Za-z0-9_-]+)\s*:", m.group(1)):
                if name.startswith("--taste-"):
                    taste += 1
                else:
                    problems.append(":root declares %s, which is not a --taste- property" % name)
    if not seen:
        problems.append("no :root block of --taste- properties")
    if taste < 4 or taste > 12:
        problems.append(":root declares %d --taste- properties, needs 4 to 12" % taste)
    return taste


def check(path):
    problems = []
    parts = os.path.abspath(path).split(os.sep)
    if (len(parts) < 3 or parts[-1] != "index.html" or parts[-3] != "taste"
            or not SLUG_RE.fullmatch(parts[-2])):
        problems.append("the path is not .../taste/<slug>/index.html with a valid slug")
    try:
        size = os.path.getsize(path)
        if size > MAX_BYTES:
            problems.append("the page is over 512 KB")
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            page = handle.read(MAX_BYTES + 1)
    except OSError as exc:
        return ["cannot read %s: %s" % (path, exc)], (0, 0, 0)
    folder = os.path.dirname(os.path.abspath(path))

    if "FILL:" in page:
        problems.append("a FILL: marker remains")

    templates = list(TEMPLATE_RE.finditer(page))
    first = templates[0].start() if templates else -1
    rules = check_header(page, first, problems)

    no_templates = TEMPLATE_RE.sub("", page)
    values = root_values(no_templates, problems)

    pieces = []      # counted pieces: (id, kind, name, w, h, body)
    source_pieces = []
    for idx, m in enumerate(templates):
        tag, body = m.group(1), m.group(2)
        pid, name = attr(tag, "id"), attr(tag, "data-name")
        w, h = attr(tag, "data-w"), attr(tag, "data-h")
        label = pid or ("#%d" % (idx + 1))
        if not pid:
            problems.append("piece %s has no id" % label)
        if not name or " · " not in name:
            problems.append("piece %s has no data-name of the form 'Kind · content'" % label)
            name = name or ""
        for key, val in (("data-w", w), ("data-h", h)):
            if val is None or not re.match(r"^\d+$", val):
                problems.append("piece %s has no integer %s" % (label, key))
        kind = name.split(" · ")[0].strip()
        row = (pid, kind, name, int(w) if (w or "").isdigit() else 0, body)
        if kind == "Source":
            source_pieces.append((idx, row))
        else:
            pieces.append(row)

    stripped = SCRIPT_RE.sub("", COMMENT_RE.sub("", page))
    ids = re.findall(r"(?:^|\s)id\s*=\s*\"([^\"]+)\"", stripped)
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        problems.append("the id %s appears more than once" % dup)

    if len(pieces) < 6 or len(pieces) > 14:
        problems.append("the page has %d pieces, needs 6 to 14" % len(pieces))
    order = [p[1] for p in pieces[:3]]
    if order != ["Palette", "Fonts", "Type scale"]:
        problems.append("the first three pieces must be Palette, Fonts, Type scale in that order")
    sig = [p for p in pieces if p[1] == "Signature"]
    if len(sig) != 1:
        problems.append("the page has %d Signature pieces, needs exactly one" % len(sig))
    elif sig[0][3] > 960:
        problems.append("the Signature piece is wider than 960")
    if len([p for p in pieces if p[1] == "Layout"]) > 1:
        problems.append("the page has more than one Layout piece")
    app = [p for p in pieces if p[1] == "Application"]
    if len(app) != 1:
        problems.append("the page has %d Application pieces, needs exactly one" % len(app))
    elif app[0][3] > 640:
        problems.append("the Application piece is wider than 640")
    motion = [p for p in pieces if p[1] == "Motion"]
    if not motion:
        problems.append("the page has no Motion piece")
    for p in motion:
        if not re.search(r"@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)", p[4]):
            problems.append("the Motion piece %s has no prefers-reduced-motion block" % p[0])
    if not [p for p in pieces if p[1] not in NAMED]:
        problems.append("the page has no element piece (buttons, inputs, cards… with states)")

    for p in pieces:
        if re.search(r"<(button|a|input)[\s>]", p[4], re.I):
            css = " ".join(STYLE_RE.findall(p[4])) + " " + " ".join(STYLE_RE.findall(no_templates))
            if ":focus-visible" not in css:
                problems.append("piece %s has a control but no :focus-visible style" % p[0])

    for m in re.finditer(r"<script\b[^>]*\bsrc\s*=", page, re.I):
        problems.append("a <script src=...> (the page is self-contained)")
        break
    for body in SCRIPT_RE.findall(page):
        if re.search(r"(?:https?:|(?<![:\w])//[\w.-]+\.)", re.sub(r"/\*.*?\*/", "", body, flags=re.S)):
            problems.append("a script refers to an outside address (the page is self-contained)")
            break
    for m in re.finditer(r"(?:src|href)\s*=\s*[\"']?\s*(?:https?:|//)", stripped, re.I):
        problems.append("an outside reference in src or href (the page is self-contained)")
        break
    if re.search(r"url\(\s*[\"']?\s*(?:https?:|//)", stripped, re.I):
        problems.append("an outside url() reference (the page is self-contained)")
    if re.search(r"@import[^;]*(?:https?:|//)", stripped, re.I):
        problems.append("an outside @import (the page is self-contained)")
    for m in re.finditer(r"@font-face\s*\{([^}]*)\}", stripped, re.I):
        src = re.search(r"src\s*:([^;]*)", m.group(1))
        if not src or "local(" not in src.group(1) or "url(" in src.group(1):
            problems.append("an @font-face whose src is not local(…)")

    outside = TEMPLATE_RE.sub(
        lambda m: "" if re.search(r"data-name\s*=\s*[\"']Source \u00b7", m.group(1))
        else m.group(0), stripped)
    if re.search(r"<(img|video|iframe)\b", outside, re.I):
        problems.append("an <img>, <video> or <iframe> outside the Source piece")

    try:
        names = os.listdir(folder)
    except OSError:
        names = []
    has_source = any(n.startswith("source.") and n != "source." for n in names)
    ignore_ok = False
    try:
        with open(os.path.join(folder, ".gitignore"), "r", encoding="utf-8") as handle:
            ignore_ok = any(ln.strip() == "source.*" for ln in handle.read().splitlines())
    except OSError:
        pass
    if has_source and not ignore_ok:
        problems.append("a source.* file is here but .gitignore does not hold source.*")
    if len(source_pieces) > 1:
        problems.append("more than one Source piece")
    if source_pieces and source_pieces[0][0] != 0:
        problems.append("the Source piece is not the first piece")
    if source_pieces and not has_source:
        problems.append("a Source piece with no source.* file beside the page")
    if re.search(r"\bsource\.[A-Za-z0-9]+", outside):
        problems.append("source.* is referenced outside the Source piece")
    return problems, (len(pieces), values, rules)


def main(argv):
    if len(argv) != 2 or argv[1] in ("-h", "--help"):
        sys.stderr.write("usage: python3 taste_check.py taste/<slug>/index.html\n")
        return 2
    problems, (pieces, values, rules) = check(argv[1])
    if problems:
        sys.stdout.write("TASTE CHECK: %d problem%s\n" % (
            len(problems), "" if len(problems) == 1 else "s"))
        for problem in problems:
            sys.stdout.write("- %s\n" % problem)
        return 1
    sys.stdout.write("TASTE CHECK: ok (%d pieces, %d values, %d rules)\n" % (
        pieces, values, rules))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
