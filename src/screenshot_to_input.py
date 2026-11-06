"""
Step 0: transcribe trade screenshots into data/original_input.txt.

Sends one or more screenshots (Bloomberg chat, a blotter, a trade ticket) to
Claude, which reads off every trade and writes it as a desk color line in the
format the rest of the pipeline parses:

    Color - ROKU Dec 145 Put sold 749x at .28; stk ref 161.04
    Color - NVDA Oct 250 Call 3k traded 1.89 (looks sold), Oct 260 Call 3k traded 1.30 (looks bot), elec live; stk ref 194.15

Everything downstream (template.py, occ_flex.py, ...) reads original_input.txt
as-is, so review the transcription before running the reports — the script
prints every line it wrote, plus anything in the image it could not read.

Usage:
    python screenshot_to_input.py shot1.png shot2.png    # replaces original_input.txt
    python screenshot_to_input.py ../data/screenshots/   # every image in a folder
    python screenshot_to_input.py --clipboard            # image currently on the clipboard (Win+Shift+S)
    python screenshot_to_input.py shot.png --append      # add to what's already there
    python screenshot_to_input.py shot.png --dry-run     # print only, write nothing

Setup (per person — nothing here is tied to one account):
    pip install anthropic pillow
    setx ANTHROPIC_API_KEY sk-ant-...      # your own key; open a new terminal after
Optional: set CLAUDE_MODEL to use a different Claude model than the default.
"""
import argparse
import base64
import io
import json
import os
import sys

OUTPUT_FILE = '../data/original_input.txt'
# Credentials come from whoever runs the script (ANTHROPIC_API_KEY in their
# environment); the model can be overridden the same way.
MODEL = os.environ.get('CLAUDE_MODEL') or 'claude-opus-5-5'
FALLBACK_MODEL = 'claude-opus-4-8'

MEDIA_TYPES = {
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.gif': 'image/gif',
    '.webp': 'image/webp',
}

SYSTEM_PROMPT = """\
You transcribe screenshots of options trade information for an equity \
derivatives desk. Your output becomes the input file of a parser, so the \
format matters as much as the numbers.

What to return
- One line per trade message, in the order they appear (top to bottom; across \
images, in the order the images are given).
- If the screenshot is a chat that already contains color lines \
("Color - ..."), copy each one character for character, dropping only the \
leading timestamp. Do not reword, reorder legs, "fix" typos, or add \
information that is not on screen.
- If a trade is shown some other way (a blotter row, a ticket, a fill \
message), write it as a color line in the desk's format:
    Color - <TICKER> <Expiry> <Strike> <Call|Put> <bot|sold> <qty>x at <price>; stk ref <stock price>
  or, when the side is not shown:
    Color - <TICKER> <Expiry> <Strike> <Call|Put> <qty>x traded <price>; stk ref <stock price>
  Leave out "; stk ref ..." if no stock reference price is visible.
- Expiry style: the standard monthly is the bare month ("Oct"); a weekly or \
non-standard date is month + day with an ordinal ("Jul31st", "Aug7th"); a \
later year than the next occurrence appends the two-digit year ("Dec27", \
"Jan28").
- Multi-leg trades stay on one line, legs separated by ", " as in \
"Color - NVDA Oct 250 Call 3k traded 1.89 (looks sold), Oct 260 Call 3k \
traded 1.30 (looks bot), elec live; stk ref 194.15", or with the desk's \
spread shorthand "Color - WBD Nov 28/Aug 29 CS 7k bot 1.44; stk ref 26.21" \
(CS call spread, PS put spread, RR risk reversal).
- FLEX color keeps its block layout: a header line "Color - <TICKER> Flex:" \
followed by one line per flex trade, e.g. \
"07/31/2026 197.51 Amer PM Put 2,500x traded 6.05 - looks sold".
- Skip greetings, chatter, order working ("can we buy 400x", "see", "ok") \
and anything that is not a completed trade.

Accuracy
- Never guess a digit. If a ticker, strike, size or price is cut off, blurry \
or ambiguous, leave that trade out of `lines` and describe it in `unreadable` \
instead (what you can see, and which part is unclear).
- Return empty lists if the images contain no trades."""

OUTPUT_SCHEMA = {
    'type': 'object',
    'properties': {
        'lines': {
            'type': 'array',
            'items': {'type': 'string'},
            'description': 'Transcribed color lines, in on-screen order.',
        },
        'unreadable': {
            'type': 'array',
            'items': {'type': 'string'},
            'description': 'Trades seen but not transcribed, with what is unclear.',
        },
    },
    'required': ['lines', 'unreadable'],
    'additionalProperties': False,
}


class TranscriptionError(RuntimeError):
    """Claude could not produce a usable transcription."""


# ── Gathering images ─────────────────────────────────────────────────────────

def collect_images(paths):
    """
    Expand files and folders into a sorted list of image paths. Folders
    contribute every supported image directly inside them, sorted by name so
    that shot_01, shot_02, ... keep their order.
    """
    images = []
    for path in paths:
        if os.path.isdir(path):
            names = sorted(n for n in os.listdir(path)
                           if os.path.splitext(n)[1].lower() in MEDIA_TYPES)
            if not names:
                raise FileNotFoundError(f"No images found in {path}")
            images.extend(os.path.join(path, n) for n in names)
        elif os.path.isfile(path):
            if os.path.splitext(path)[1].lower() not in MEDIA_TYPES:
                raise ValueError(
                    f"{path}: unsupported image type (use "
                    f"{', '.join(sorted(MEDIA_TYPES))})")
            images.append(path)
        else:
            raise FileNotFoundError(f"{path} not found")
    return images


def image_block_from_bytes(data, media_type):
    return {
        'type': 'image',
        'source': {
            'type': 'base64',
            'media_type': media_type,
            'data': base64.standard_b64encode(data).decode('ascii'),
        },
    }


def image_block_from_file(path):
    with open(path, 'rb') as fh:
        data = fh.read()
    media_type = MEDIA_TYPES[os.path.splitext(path)[1].lower()]
    return image_block_from_bytes(data, media_type)


def image_block_from_clipboard():
    """Grab the image on the clipboard (e.g. after Win+Shift+S) as PNG."""
    try:
        from PIL import ImageGrab
    except ImportError as exc:
        raise RuntimeError("--clipboard needs Pillow: pip install pillow") from exc

    grabbed = ImageGrab.grabclipboard()
    if grabbed is None:
        raise ValueError("No image on the clipboard. Take a screenshot "
                         "(Win+Shift+S) and try again.")
    if isinstance(grabbed, list):
        # Files copied in Explorer come back as a list of paths.
        return [image_block_from_file(p) for p in collect_images(grabbed)]

    buf = io.BytesIO()
    grabbed.save(buf, format='PNG')
    return [image_block_from_bytes(buf.getvalue(), 'image/png')]


# ── Calling Claude ───────────────────────────────────────────────────────────

def build_request(image_blocks):
    """Request body for client.beta.messages.create."""
    n = len(image_blocks)
    content = list(image_blocks) + [{
        'type': 'text',
        'text': (f"Transcribe the trades in {'this screenshot' if n == 1 else f'these {n} screenshots'}."),
    }]
    request = {
        'model': MODEL,
        'max_tokens': 16000,
        'system': SYSTEM_PROMPT,
        'messages': [{'role': 'user', 'content': content}],
        'output_config': {
            'effort': 'medium',
            'format': {'type': 'json_schema', 'schema': OUTPUT_SCHEMA},
        },
    }
    if MODEL == 'claude-opus-5-5':
        # On a safety-classifier decline, retry once on another model inside
        # the same call instead of failing the step. Only set for the default
        # model; a CLAUDE_MODEL override runs without it.
        request['betas'] = ['server-side-fallback-2026-06-01']
        request['fallbacks'] = [{'model': FALLBACK_MODEL}]
    return request


def parse_response(response):
    """Pull {'lines': [...], 'unreadable': [...]} out of a Messages response."""
    if response.stop_reason == 'refusal':
        details = getattr(response, 'stop_details', None)
        why = getattr(details, 'explanation', None) or 'no explanation given'
        raise TranscriptionError(f"Claude declined to transcribe the image ({why}).")
    if response.stop_reason == 'max_tokens':
        raise TranscriptionError("Transcription was cut off (max_tokens). "
                                 "Send fewer screenshots per run.")

    text = ''.join(b.text for b in response.content if b.type == 'text')
    try:
        result = json.loads(text)
    except json.JSONDecodeError as exc:
        raise TranscriptionError(f"Unexpected reply from Claude: {text[:200]!r}") from exc

    lines = [ln.strip() for ln in result.get('lines', []) if ln.strip()]
    unreadable = [u.strip() for u in result.get('unreadable', []) if u.strip()]
    return lines, unreadable


def transcribe(image_blocks, client=None):
    """Send the images to Claude and return (lines, unreadable)."""
    if not image_blocks:
        raise ValueError("No screenshots given.")
    import anthropic
    try:
        if client is None:
            client = anthropic.Anthropic()
        response = client.beta.messages.create(**build_request(image_blocks))
    except anthropic.AuthenticationError as exc:
        raise TranscriptionError(
            "Anthropic API key rejected. Check ANTHROPIC_API_KEY.") from exc
    except anthropic.APIConnectionError as exc:
        raise TranscriptionError(
            "Could not reach the Anthropic API. Check the network / proxy.") from exc
    except anthropic.APIStatusError as exc:
        raise TranscriptionError(
            f"Anthropic API error {exc.status_code}: {exc.message}") from exc
    except TypeError as exc:
        # Raised by the client when no credentials can be resolved at all.
        if 'api_key' in str(exc) or 'auth' in str(exc).lower():
            raise TranscriptionError(
                "No Anthropic API key found. Set ANTHROPIC_API_KEY, e.g. "
                "setx ANTHROPIC_API_KEY sk-ant-... (then open a new terminal).") from exc
        raise
    return parse_response(response)


# ── Writing original_input.txt ───────────────────────────────────────────────

def write_lines(lines, output=OUTPUT_FILE, append=False):
    """Replace (or append to) the chat log with the transcribed lines."""
    if append and os.path.exists(output) and os.path.getsize(output) > 0:
        with open(output, 'r', encoding='utf-8') as fh:
            existing = fh.read()
        sep = '' if existing.endswith('\n') else '\n'
        body = existing + sep + '\n'.join(lines) + '\n'
    else:
        body = '\n'.join(lines) + '\n'
    with open(output, 'w', encoding='utf-8') as fh:
        fh.write(body)


def report(lines, unreadable, out=sys.stdout):
    print(f"\nTranscribed {len(lines)} line(s):", file=out)
    for ln in lines:
        print(f"  {ln}", file=out)
    if unreadable:
        print(f"\nCould NOT read {len(unreadable)} trade(s) — add these by hand:",
              file=out)
        for u in unreadable:
            print(f"  ? {u}", file=out)


def run(paths=(), clipboard=False, output=OUTPUT_FILE, append=False,
        dry_run=False, client=None):
    """
    Transcribe screenshots and write them to `output`. Returns the lines.
    Refuses to overwrite the chat log with nothing.
    """
    blocks = []
    if clipboard:
        blocks.extend(image_block_from_clipboard())
    images = collect_images(paths)
    blocks.extend(image_block_from_file(p) for p in images)
    if not blocks:
        raise ValueError("Give at least one screenshot path, or --clipboard.")

    print(f"Sending {len(blocks)} screenshot(s) to {MODEL} ...")
    lines, unreadable = transcribe(blocks, client=client)
    report(lines, unreadable)

    if not lines:
        raise TranscriptionError(
            f"No trades found in the screenshot(s); {output} left unchanged.")
    if dry_run:
        print(f"\n--dry-run: {output} not written.")
    else:
        write_lines(lines, output, append=append)
        verb = 'Appended to' if append else 'Wrote'
        print(f"\n{verb} {output}. Check it before running the reports.")
    return lines


if __name__ == '__main__':
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    parser = argparse.ArgumentParser(
        description="Transcribe trade screenshots into original_input.txt "
                    "with Claude.")
    parser.add_argument('images', nargs='*',
                        help="Screenshot files and/or folders of screenshots.")
    parser.add_argument('--clipboard', action='store_true',
                        help="Also use the image currently on the clipboard.")
    parser.add_argument('--output', default=OUTPUT_FILE,
                        help=f"File to write (default: {OUTPUT_FILE}).")
    parser.add_argument('--append', action='store_true',
                        help="Add to the existing file instead of replacing it.")
    parser.add_argument('--dry-run', action='store_true',
                        help="Print the transcription without writing it.")
    args = parser.parse_args()

    if not args.images and not args.clipboard:
        parser.error("give at least one screenshot, or --clipboard")
    try:
        run(args.images, clipboard=args.clipboard, output=args.output,
            append=args.append, dry_run=args.dry_run)
    except (TranscriptionError, ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
