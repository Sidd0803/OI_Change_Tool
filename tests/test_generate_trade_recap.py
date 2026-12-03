"""generate_trade_recap.py: recap_input.txt -> rows for the HTML."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
os.chdir(ROOT)
sys.path.insert(0, 'src')
import generate_trade_recap as gtr

SEP = '-' * 33


def parse(text):
    with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False,
                                     encoding='utf-8') as fh:
        fh.write(text)
    try:
        return gtr.parse_file(fh.name)
    finally:
        os.unlink(fh.name)


class TestParseFile(unittest.TestCase):
    def test_single_trade_block(self):
        date, trades = parse(
            f"Trade Recap 12/2/2026\n{SEP}\n"
            "Color - GSAT Jan 65 Put sold 7,000x at .10; stk ref 86.53\n"
            "GSAT Jan 65 Put OI Change: -3244\n"
            f"Volume = 7050\n{SEP}\n")
        self.assertEqual(date, '12/2/2026')
        self.assertEqual(trades, [{
            'desc': 'GSAT Jan 65 Put sold 7,000x at .10; stk ref 86.53',
            'oi': [('GSAT Jan 65 Put OI Change', '-3,244')],
            'volume': '7050'}])

    def test_grouped_prints_each_get_the_oi_and_volume(self):
        # consolidate.py groups fills of one structure at different prices
        # under one OI Change line; every fill must still show it.
        _, trades = parse(
            f"Trade Recap 12/2/2026\n{SEP}\n"
            "Color - NSC Jan 330 Put bot 1,000x for 12.20; stk ref 327.25\n"
            "Color - NSC Jan 330 Put bot 500x for 12.30; stk ref 327.10\n"
            "NSC Jan 330 Put OI Change: 1500\n"
            f"Volume = 1600\n{SEP}\n"
            "Color - GSAT Jan 65 Put sold 7,000x at .10; stk ref 86.53\n"
            "GSAT Jan 65 Put OI Change: -3244\n"
            f"Volume = 7050\n{SEP}\n")
        self.assertEqual([t['desc'][:30] for t in trades], [
            'NSC Jan 330 Put bot 1,000x for',
            'NSC Jan 330 Put bot 500x for 1',
            'GSAT Jan 65 Put sold 7,000x at'])
        for t in trades[:2]:
            self.assertEqual(t['oi'], [('NSC Jan 330 Put OI Change', '+1,500')])
            self.assertEqual(t['volume'], '1600')
        self.assertEqual(trades[2]['volume'], '7050')

    def test_grouped_two_leg_block_shares_both_legs(self):
        _, trades = parse(
            f"{SEP}\n"
            "Color - CZR Jun 25 Put / Jan 30 Call bot 114x for .40\n"
            "Color - CZR Jun 25 Put / Jan 30 Call bot 200x for .42\n"
            "CZR Jun 25 Put OI Change: 10\n"
            "CZR Jan 30 Call OI Change: -5\n"
            f"Volume = 314x320\n{SEP}\n")
        self.assertEqual(len(trades), 2)
        for t in trades:
            self.assertEqual([v for _, v in t['oi']], ['+10', '-5'])
            self.assertEqual(t['volume'], '314x320')
        trades[0]['oi'].append(('x', '1'))          # rows don't share a list
        self.assertEqual(len(trades[1]['oi']), 2)

    def test_trade_after_oi_without_separator_starts_a_new_block(self):
        _, trades = parse(
            "Color - A Jan 10 Call bot 1x at 1\n"
            "A Jan 10 Call OI Change: 1\n"
            "Volume = 1\n"
            "Color - B Jan 10 Call bot 2x at 1\n"
            "B Jan 10 Call OI Change: 2\n"
            "Volume = 2\n")
        self.assertEqual([(t['desc'][0], t['volume']) for t in trades],
                         [('A', '1'), ('B', '2')])

    def test_html_shows_oi_on_every_grouped_row(self):
        _, trades = parse(
            f"{SEP}\n"
            "Color - NSC Jan 330 Put bot 1,000x for 12.20\n"
            "Color - NSC Jan 330 Put bot 500x for 12.30\n"
            "NSC Jan 330 Put OI Change: 1500\n"
            f"Volume = 1600\n{SEP}\n")
        html = gtr.build_html('12/2/2026', trades)
        self.assertEqual(html.count('NSC Jan 330 Put OI Change'), 2)
        self.assertEqual(html.count('Total Volume OTD'), 2)


if __name__ == '__main__':
    unittest.main()
