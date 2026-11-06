"""
Step 0 (screenshot_to_input.py). Claude is replaced with a fake client, so
these run offline and need no API key.
"""
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
os.chdir(ROOT)
sys.path.insert(0, 'src')
import screenshot_to_input as sti
import template

# Smallest valid PNG (1x1), so the image path is exercised for real.
PNG_1x1 = bytes.fromhex(
    '89504e470d0a1a0a0000000d4948445200000001000000010806000000'
    '1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082')


def fake_response(payload=None, stop_reason='end_turn', text=None):
    if text is None:
        text = json.dumps(payload)
    return SimpleNamespace(
        stop_reason=stop_reason,
        stop_details=None,
        content=[SimpleNamespace(type='thinking', thinking=''),
                 SimpleNamespace(type='text', text=text)],
    )


class FakeClient:
    """Records the request and returns a canned response."""

    def __init__(self, response):
        self.requests = []
        outer = self

        class _Messages:
            def create(self, **kwargs):
                outer.requests.append(kwargs)
                return response

        self.beta = SimpleNamespace(messages=_Messages())


class TempDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def png(self, name):
        path = os.path.join(self.dir, name)
        with open(path, 'wb') as fh:
            fh.write(PNG_1x1)
        return path


class TestCollectImages(TempDir):
    def test_folder_sorted_by_name_and_skips_non_images(self):
        self.png('shot_02.png')
        self.png('shot_01.png')
        with open(os.path.join(self.dir, 'notes.txt'), 'w') as fh:
            fh.write('x')
        got = [os.path.basename(p) for p in sti.collect_images([self.dir])]
        self.assertEqual(got, ['shot_01.png', 'shot_02.png'])

    def test_empty_folder_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            sti.collect_images([self.dir])

    def test_unsupported_file_type(self):
        path = os.path.join(self.dir, 'shot.bmp')
        open(path, 'wb').close()
        with self.assertRaises(ValueError):
            sti.collect_images([path])

    def test_missing_path(self):
        with self.assertRaises(FileNotFoundError):
            sti.collect_images([os.path.join(self.dir, 'nope.png')])


class TestRequest(TempDir):
    def test_images_precede_the_instruction_and_schema_is_set(self):
        blocks = [sti.image_block_from_file(self.png('a.png')),
                  sti.image_block_from_file(self.png('b.jpg'))]
        req = sti.build_request(blocks)
        content = req['messages'][0]['content']
        self.assertEqual([b['type'] for b in content], ['image', 'image', 'text'])
        self.assertEqual(content[1]['source']['media_type'], 'image/jpeg')
        self.assertIn('2 screenshots', content[2]['text'])
        self.assertEqual(req['output_config']['format']['type'], 'json_schema')
        self.assertNotIn('temperature', req)

    def test_no_credentials_in_request(self):
        req = sti.build_request([sti.image_block_from_file(self.png('a.png'))])
        self.assertNotIn('api_key', json.dumps(req))


class TestParseResponse(unittest.TestCase):
    def test_strips_blank_lines(self):
        lines, bad = sti.parse_response(fake_response(
            {'lines': ['Color - A Oct 10 Call 1k traded 1.00', '  '],
             'unreadable': ['ZZZ strike cut off']}))
        self.assertEqual(lines, ['Color - A Oct 10 Call 1k traded 1.00'])
        self.assertEqual(bad, ['ZZZ strike cut off'])

    def test_refusal(self):
        with self.assertRaises(sti.TranscriptionError):
            sti.parse_response(fake_response({}, stop_reason='refusal'))

    def test_truncated(self):
        with self.assertRaises(sti.TranscriptionError):
            sti.parse_response(fake_response({}, stop_reason='max_tokens'))

    def test_not_json(self):
        with self.assertRaises(sti.TranscriptionError):
            sti.parse_response(fake_response(text='sorry, no'))


class TestRun(TempDir):
    LINES = [
        'Color - ROKU Dec 145 Put sold 749x at .28; stk ref 161.04',
        'Color - BHF Nov 40 Put bot 301x for 1.00; stk ref 43.505',
    ]

    def output(self, existing=None):
        path = os.path.join(self.dir, 'original_input.txt')
        if existing is not None:
            with open(path, 'w', encoding='utf-8') as fh:
                fh.write(existing)
        return path

    def read(self, path):
        with open(path, encoding='utf-8') as fh:
            return fh.read()

    def run_with(self, payload, **kwargs):
        client = FakeClient(fake_response(payload))
        return sti.run([self.png('shot.png')], client=client, **kwargs), client

    def test_replaces_file(self):
        out = self.output('old chat\n')
        self.run_with({'lines': self.LINES, 'unreadable': []}, output=out)
        self.assertEqual(self.read(out), '\n'.join(self.LINES) + '\n')

    def test_append_keeps_existing(self):
        out = self.output('Color - AES Jan 16 Call bot 100x for .01')
        self.run_with({'lines': self.LINES, 'unreadable': []},
                      output=out, append=True)
        self.assertEqual(self.read(out).splitlines(),
                         ['Color - AES Jan 16 Call bot 100x for .01'] + self.LINES)

    def test_dry_run_writes_nothing(self):
        out = self.output('old chat\n')
        self.run_with({'lines': self.LINES, 'unreadable': []},
                      output=out, dry_run=True)
        self.assertEqual(self.read(out), 'old chat\n')

    def test_no_trades_leaves_file_alone(self):
        out = self.output('old chat\n')
        with self.assertRaises(sti.TranscriptionError):
            self.run_with({'lines': [], 'unreadable': []}, output=out)
        self.assertEqual(self.read(out), 'old chat\n')

    def test_nothing_to_send(self):
        with self.assertRaises(ValueError):
            sti.run([], client=FakeClient(None), output=self.output())

    def test_output_feeds_template(self):
        """The transcription is a valid chat log for step 1."""
        out = self.output()
        self.run_with({'lines': self.LINES, 'unreadable': []}, output=out)
        tpl = os.path.join(self.dir, 'template.txt')
        template.template(out, tpl)
        text = self.read(tpl)
        self.assertIn('ROKU Dec 145 Put OI Change:', text)
        self.assertIn('BHF Nov 40 Put OI Change:', text)


if __name__ == '__main__':
    unittest.main()
