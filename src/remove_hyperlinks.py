"""
Clean the trade recap HTML before it goes out.

HTML port of MA_tool/remove_hyperlinks.py (which does the same to the M&A
written note .docx):

  * Links to insidearbitrage.com are unlinked: the link text stays, as plain
    text in the surrounding colour, with no underline.
  * Any other link is kept, in the standard link blue.
  * The font is set to Roboto (Arial / sans-serif stay as fallbacks for mail
    clients that don't have Roboto).

generate_trade_recap.build_html() runs this on every recap, so it happens
automatically in report 1. It can also be run on an existing file:

    python remove_hyperlinks.py ../data/trade_recap.html            # in place
    python remove_hyperlinks.py in.html out.html
"""
import re
import sys

DOMAIN = "insidearbitrage.com"
FONT_NAME = "Roboto"
LINK_COLOR = "#0563C1"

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


def main(argv):
    if not argv:
        print(__doc__)
        return 1
    src = argv[0]
    dst = argv[1] if len(argv) > 1 else src
    with open(src, encoding='utf-8') as fh:
        html = fh.read()
    with open(dst, 'w', encoding='utf-8') as fh:
        fh.write(clean_html(html, verbose=True))
    print(f"Saved to: {dst}")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
