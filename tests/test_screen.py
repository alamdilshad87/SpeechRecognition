import threading
import time
import unittest

from flow.screen import ScreenReader, read_window_text


class ScreenSmoke(unittest.TestCase):
    def test_reads_window_text_without_raising(self):
        out = {}
        t = threading.Thread(target=lambda: out.setdefault("text", read_window_text(max_s=1.0)))
        t0 = time.perf_counter()
        t.start()
        t.join(10)
        self.assertFalse(t.is_alive(), "reading the screen hung")
        self.assertIsInstance(out.get("text"), str)
        self.assertLess(time.perf_counter() - t0, 10)

    def test_screen_reader_returns_list_quickly(self):
        r = ScreenReader().start()
        t0 = time.perf_counter()
        self.assertIsInstance(r.terms(wait_s=0.2), list)
        self.assertLess(time.perf_counter() - t0, 1.0)


if __name__ == "__main__":
    unittest.main()
