import unittest

from flow.overlay import PILL_Y, W, Painter, tail, wrap


class PainterTest(unittest.TestCase):
    def test_every_state_draws_at_every_scale(self):
        for scale in (1.0, 1.25, 2.0):
            p = Painter(scale)
            for state, w, h in (("idle", 46, 9), ("listening", 178, 42), ("processing", 112, 42),
                                ("message", 260, 42)):
                im = p.frame(state, w, h, 1.0, [0.5] * 32, True, 65, "Ready", "some live words " * 20)
                self.assertEqual(im.size, p.size)
                self.assertGreater(im.getpixel((round(W / 2 * scale), round(PILL_Y * scale)))[3], 100)
                self.assertEqual(im.getpixel((0, im.height - 1))[3], 0)     # corners stay clear

    def test_tail_starts_at_a_word(self):
        t = tail("alpha beta gamma delta", 12)
        self.assertEqual(t, "… gamma delta")
        self.assertEqual(tail("short"), "short")

    def test_wrap_keeps_every_word(self):
        words = "one two three four five six seven eight nine ten"
        self.assertEqual(" ".join(wrap(words, Painter().body, 90)), words)


if __name__ == "__main__":
    unittest.main()
