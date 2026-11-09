"""remove_hyperlinks.py: link cleanup + Roboto on the trade recap HTML."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
os.chdir(ROOT)
sys.path.insert(0, 'src')
import remove_hyperlinks as rh
import generate_trade_recap as gtr


class TestRemoveHyperlinks(unittest.TestCase):
    def test_unlinks_domain_and_keeps_text(self):
        html = ('see <a href="https://www.insidearbitrage.com/deal/1">WBD deal</a> '
                'and <A HREF=\'http://InsideArbitrage.com/x\'>more</A>')
        out, n = rh.remove_hyperlinks_by_domain(html)
        self.assertEqual(n, 2)
        self.assertEqual(out, 'see WBD deal and more')

    def test_other_links_kept_in_link_blue(self):
        html = '<a href="https://example.com" style="color:red;font-size:10px">x</a>'
        out, n = rh.remove_hyperlinks_by_domain(html)
        self.assertEqual(n, 0)
        self.assertIn('href="https://example.com"', out)
        self.assertIn('color:#0563C1', out)
        self.assertNotIn('color:red', out)
        self.assertIn('font-size:10px', out)

    def test_other_link_without_style_gets_one(self):
        out, _ = rh.remove_hyperlinks_by_domain('<a href="https://x.com">x</a>')
        self.assertEqual(out, '<a href="https://x.com" style="color:#0563C1;">x</a>')

    def test_no_links_is_unchanged(self):
        html = '<td style="color:#3D3D3D;">plain</td>'
        self.assertEqual(rh.remove_hyperlinks_by_domain(html), (html, 0))


class TestApplyFont(unittest.TestCase):
    def test_roboto_first_with_fallbacks(self):
        out = rh.apply_font('style="font-family:Arial,sans-serif;border:0"')
        self.assertEqual(out, 'style="font-family:Roboto,Arial,sans-serif;border:0"')

    def test_idempotent(self):
        once = rh.apply_font('style="font-family:Arial,sans-serif;"')
        self.assertEqual(rh.apply_font(once), once)


class TestRecapIsCleaned(unittest.TestCase):
    def test_build_html_applies_cleanup(self):
        trades = [{'desc': 'WBD Nov 25 Put 1k traded .50 '
                           '<a href="https://www.insidearbitrage.com/wbd">deal</a>',
                   'oi': [('WBD Nov 25 Put OI Change', '+500')], 'volume': '1,200'}]
        html = gtr.build_html('11/5/2026', trades)
        self.assertNotIn('<a ', html)
        self.assertIn('traded .50 deal', html)
        self.assertIn('font-family:Roboto,Arial,sans-serif', html)
        self.assertNotIn('font-family:Arial', html)

    def test_cli_in_place(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'r.html')
            with open(path, 'w', encoding='utf-8') as fh:
                fh.write('<table style="font-family:Arial;"><a href="https://insidearbitrage.com">x</a></table>')
            self.assertEqual(rh.main([path]), 0)
            with open(path, encoding='utf-8') as fh:
                self.assertEqual(fh.read(),
                                 '<table style="font-family:Roboto,Arial;">x</table>')


def _docx_with_links(path):
    """Word file with one insidearbitrage.com link, one other link, plain text."""
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    doc = Document()
    p = doc.add_paragraph()
    p.add_run('Deal: ')
    for url, text in (('https://www.insidearbitrage.com/deal', 'WBD/PSKY'),
                      ('https://www.sec.gov/filing', 'S-4')):
        r_id = doc.part.relate_to(url, rh._HYPERLINK_RELTYPE, is_external=True)
        link = OxmlElement('w:hyperlink')
        link.set(qn('r:id'), r_id)
        run = OxmlElement('w:r')
        t = OxmlElement('w:t')
        t.text = text
        run.append(t)
        link.append(run)
        p._p.append(link)
    doc.save(path)


class TestCleanDocx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.src = os.path.join(self.tmp.name, 'note.docx')
        self.dst = os.path.join(self.tmp.name, 'note_cleaned.docx')
        _docx_with_links(self.src)

    def tearDown(self):
        self.tmp.cleanup()

    def xml(self):
        from docx import Document
        return Document(self.dst).element.body.xml

    def test_unlinks_domain_keeps_other_link(self):
        self.assertEqual(rh.clean_docx(self.src, self.dst), 1)
        body = self.xml()
        self.assertEqual(body.count('<w:hyperlink'), 1)
        self.assertIn('WBD/PSKY', body)
        self.assertNotIn(rh._MARKER, body)

    def test_formatting(self):
        rh.clean_docx(self.src, self.dst)
        body = self.xml()
        self.assertEqual(body.count('w:ascii="Roboto"'), 3)
        self.assertIn('w:val="000000"', body)   # unlinked run is black
        self.assertIn('w:val="0563C1"', body)   # remaining link is blue
        self.assertIn('<w:u w:val="none"/>', body)

    def test_cli_defaults_to_data_note(self):
        orig = (rh.NOTE_FILE, rh.NOTE_CLEANED_FILE)
        rh.NOTE_FILE, rh.NOTE_CLEANED_FILE = self.src, self.dst
        try:
            self.assertEqual(rh.main([]), 0)
        finally:
            rh.NOTE_FILE, rh.NOTE_CLEANED_FILE = orig
        self.assertTrue(os.path.exists(self.dst))

    def test_default_paths_point_at_data_folder(self):
        self.assertEqual(os.path.dirname(rh.NOTE_FILE),
                         os.path.normpath(os.path.join(ROOT, 'data')))
        self.assertEqual(os.path.basename(rh.NOTE_FILE), 'MA_written_note.docx')


if __name__ == '__main__':
    unittest.main()
