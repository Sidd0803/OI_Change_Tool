"""
Unlink insidearbitrage.com hyperlinks and set the font to Roboto.

Works on two kinds of file, with the same rules for both:

  * Links to insidearbitrage.com are unlinked: the link text stays, as plain
    text (black, no underline).
  * Any other link is kept, in the standard link blue (#0563C1).
  * The font is set to Roboto.

1. The M&A written note (Word). Reads data/MA_written_note.docx and writes
   data/MA_written_note_cleaned.docx. Ported from MA_tool/remove_hyperlinks.py.
2. The trade recap HTML. generate_trade_recap.build_html() runs clean_html()
   on every recap. In HTML, Arial / sans-serif stay as fallback fonts for mail
   clients that don't have Roboto.

run_pipeline.py cleans the note as part of report 1 (trade recap), whenever
data/MA_written_note.docx exists.

Usage:
    python remove_hyperlinks.py                          # data/MA_written_note.docx -> ..._cleaned.docx
    python remove_hyperlinks.py note.docx [out.docx]     # any Word file
    python remove_hyperlinks.py recap.html [out.html]    # HTML, in place if no out
"""
import os
import re
import sys

DOMAIN = "insidearbitrage.com"
FONT_NAME = "Roboto"
LINK_COLOR = "#0563C1"

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data')
NOTE_FILE = os.path.normpath(os.path.join(DATA_DIR, 'MA_written_note.docx'))
NOTE_CLEANED_FILE = os.path.normpath(os.path.join(DATA_DIR, 'MA_written_note_cleaned.docx'))


# ── HTML (trade recap) ───────────────────────────────────────────────────────

_ANCHOR_RE = re.compile(r'<a\b([^>]*)>(.*?)</a\s*>', re.IGNORECASE | re.DOTALL)
_HREF_RE = re.compile(r'''\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))''',
                      re.IGNORECASE)
_STYLE_RE = re.compile(r'''\bstyle\s*=\s*(?:"([^"]*)"|'([^']*)')''', re.IGNORECASE)
_FONT_FAMILY_RE = re.compile(r'font-family\s*:\s*([^;"\']*)', re.IGNORECASE)


def _href(attrs):
    m = _HREF_RE.search(attrs)
    if not m:
        return ''
    return next(g for g in m.groups() if g is not None)


def _with_link_color(attrs):
    """Set color on an anchor's style attribute, adding one if needed."""
    m = _STYLE_RE.search(attrs)
    if not m:
        return f'{attrs} style="color:{LINK_COLOR};"'
    style = m.group(1) if m.group(1) is not None else m.group(2)
    style = re.sub(r'(?<![-\w])color\s*:[^;]*;?', '', style, flags=re.IGNORECASE).strip()
    if style and not style.endswith(';'):
        style += ';'
    return attrs[:m.start()] + f'style="{style}color:{LINK_COLOR};"' + attrs[m.end():]


def remove_hyperlinks_by_domain(html, domain=DOMAIN):
    """Unlink anchors whose href contains `domain`. Returns (html, count)."""
    removed = 0

    def repl(m):
        nonlocal removed
        attrs, text = m.group(1), m.group(2)
        if domain.lower() in _href(attrs).lower():
            removed += 1
            return text
        return f'<a{_with_link_color(attrs)}>{text}</a>'

    return _ANCHOR_RE.sub(repl, html), removed


def apply_font(html, font=FONT_NAME):
    """Put `font` first in every font-family declaration."""
    def repl(m):
        families = [f.strip() for f in m.group(1).split(',') if f.strip()]
        families = [f for f in families if f.strip('\'"').lower() != font.lower()]
        return 'font-family:' + ','.join([font] + families)

    return _FONT_FAMILY_RE.sub(repl, html)


def clean_html(html, verbose=False):
    html, removed = remove_hyperlinks_by_domain(html)
    html = apply_font(html)
    if verbose:
        print(f"Removed {removed} {DOMAIN} hyperlink(s); applied '{FONT_NAME}' font.")
    return html


def clean_html_file(src, dst=None):
    dst = dst or src
    with open(src, encoding='utf-8') as fh:
        html = fh.read()
    with open(dst, 'w', encoding='utf-8') as fh:
        fh.write(clean_html(html, verbose=True))
    print(f"Saved to: {dst}")


# ── Word (M&A written note) ──────────────────────────────────────────────────
# python-docx is imported inside these functions so the HTML recap path does
# not need it installed.

_MARKER = "data-removed-hyperlink"
_HYPERLINK_RELTYPE = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink")


def remove_docx_hyperlinks_by_domain(doc, domain=DOMAIN):
    """Unwrap <w:hyperlink> elements pointing at `domain`. Returns the count."""
    from docx.oxml.ns import qn

    target_rids = {
        rId for rId, rel in doc.part.rels.items()
        if rel.reltype == _HYPERLINK_RELTYPE and domain in rel.target_ref
    }
    if not target_rids:
        return 0

    hyperlinks = [
        el for el in doc.element.body.iter(qn("w:hyperlink"))
        if el.get(qn("r:id")) in target_rids
    ]
    for hyperlink in hyperlinks:
        parent = hyperlink.getparent()
        idx = list(parent).index(hyperlink)
        for child in list(hyperlink):
            if child.tag == qn("w:r"):
                child.set(_MARKER, "1")
            parent.insert(idx, child)
            idx += 1
        parent.remove(hyperlink)
    return len(hyperlinks)


def _docx_set(rPr, tag, val):
    from docx.oxml.ns import qn
    from lxml import etree

    el = rPr.find(qn(tag))
    if el is None:
        el = etree.SubElement(rPr, qn(tag))
    el.set(qn("w:val"), val)


def apply_docx_formatting(doc, font=FONT_NAME):
    """Roboto on every run; unlinked runs black/no underline; links blue."""
    from docx.oxml.ns import qn
    from lxml import etree

    for run_el in doc.element.body.iter(qn("w:r")):
        in_hyperlink = any(a.tag == qn("w:hyperlink") for a in run_el.iterancestors())
        was_removed_hyperlink = run_el.get(_MARKER) == "1"
        if was_removed_hyperlink:
            del run_el.attrib[_MARKER]

        rPr = run_el.find(qn("w:rPr"))
        if rPr is None:
            rPr = etree.Element(qn("w:rPr"))
            run_el.insert(0, rPr)

        rFonts = rPr.find(qn("w:rFonts"))
        if rFonts is None:
            rFonts = etree.SubElement(rPr, qn("w:rFonts"))
        for attr in ("w:ascii", "w:hAnsi", "w:cs"):
            rFonts.set(qn(attr), font)

        if was_removed_hyperlink or in_hyperlink:
            _docx_set(rPr, "w:color",
                      "000000" if was_removed_hyperlink else LINK_COLOR.lstrip('#'))
            if was_removed_hyperlink:
                _docx_set(rPr, "w:u", "none")
            rStyle = rPr.find(qn("w:rStyle"))
            if rStyle is not None:
                rPr.remove(rStyle)


def clean_docx(src=None, dst=None):
    """
    Clean a Word file and save it to `dst`. Returns the hyperlink count.
    Defaults to data/MA_written_note.docx -> data/MA_written_note_cleaned.docx.
    """
    from docx import Document

    src = src or NOTE_FILE
    dst = dst or NOTE_CLEANED_FILE
    doc = Document(src)
    count = remove_docx_hyperlinks_by_domain(doc)
    apply_docx_formatting(doc)
    doc.save(dst)
    print(f"Removed {count} {DOMAIN} hyperlink(s); applied '{FONT_NAME}' font.")
    print(f"Saved to: {dst}")
    return count


def _default_cleaned_name(src):
    root, ext = os.path.splitext(src)
    return f"{root}_cleaned{ext}"


def main(argv):
    if not argv:
        if not os.path.exists(NOTE_FILE):
            print(f"{NOTE_FILE} not found. Put the M&A written note there, "
                  f"or pass a file path.", file=sys.stderr)
            return 1
        clean_docx()
        return 0

    src = argv[0]
    dst = argv[1] if len(argv) > 1 else None
    ext = os.path.splitext(src)[1].lower()
    if ext == '.docx':
        clean_docx(src, dst or _default_cleaned_name(src))
    elif ext in ('.html', '.htm'):
        clean_html_file(src, dst)
    else:
        print(f"Unsupported file type: {src} (use .docx or .html)", file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
