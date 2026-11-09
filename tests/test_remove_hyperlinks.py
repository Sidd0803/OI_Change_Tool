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


if __name__ == '__main__':
    unittest.main()
