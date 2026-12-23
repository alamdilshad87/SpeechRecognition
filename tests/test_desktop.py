"""Windows glue: which app is in front, start with Windows, paste, one copy at a time."""
import unittest
from unittest import mock

from flow import inserter, startup
from flow.apps import app_name, is_chat
from flow.single import SingleInstance


class AppsTest(unittest.TestCase):
    def test_friendly_names(self):
        self.assertEqual(app_name(r"C:\\x\\chrome.exe", "Inbox"), "Chrome")
        self.assertEqual(app_name(r"C:\\x\\Code.exe", "a.py"), "VS Code")
        self.assertEqual(app_name(r"C:\\x\\my-tool.exe", ""), "My-tool")
        self.assertEqual(app_name("", ""), "")

    def test_chat_sites_in_a_browser_count_as_chat(self):
        self.assertEqual(app_name(r"C:\\x\\chrome.exe", "(2) WhatsApp - Google Chrome"), "WhatsApp")
        self.assertTrue(is_chat("WhatsApp"))
        self.assertFalse(is_chat("Chrome"))


class StartupTest(unittest.TestCase):
    NAME = "FlowDictationUnitTest"   # never the real entry

    def tearDown(self):
        startup.set_enabled(False, self.NAME)

    def test_on_and_off(self):
        self.assertFalse(startup.is_enabled(self.NAME))
        startup.set_enabled(True, self.NAME)
        self.assertTrue(startup.is_enabled(self.NAME))
        startup.set_enabled(False, self.NAME)
        self.assertFalse(startup.is_enabled(self.NAME))

    def test_command_runs_without_a_console(self):
        self.assertIn("pythonw", startup.command())
        self.assertIn("main.py", startup.command())


class SingleInstanceTest(unittest.TestCase):
    def test_second_copy_is_refused(self):
        a, b = SingleInstance("FlowUnitTest"), SingleInstance("FlowUnitTest")
        self.assertTrue(a.first)
        self.assertFalse(b.first)
        b.release()
        a.release()
        c = SingleInstance("FlowUnitTest")
        self.assertTrue(c.first)
        c.release()


class InsertTest(unittest.TestCase):
    def run_insert(self, text, clip_text, has_other):
        with mock.patch.object(inserter, "keyboard") as kb, mock.patch.object(inserter, "pyperclip") as pc, \
                mock.patch.object(inserter, "_has_non_text", return_value=has_other), \
                mock.patch.object(inserter.time, "sleep"):
            kb.is_pressed.return_value = False
            pc.paste.return_value = clip_text
            inserter.insert_text(text, restore_clipboard=False)
            return kb, pc

    def test_pastes(self):
        kb, pc = self.run_insert("Hello", "old", False)
        pc.copy.assert_called_with("Hello")
        kb.send.assert_called_with("ctrl+v")

    def test_copied_picture_survives(self):
        kb, pc = self.run_insert("Hello", "", True)
        pc.copy.assert_not_called()
        kb.write.assert_called_once()

    def test_enter_is_pressed_after(self):
        with mock.patch.object(inserter, "keyboard") as kb, mock.patch.object(inserter, "pyperclip"), \
                mock.patch.object(inserter, "_has_non_text", return_value=False), \
                mock.patch.object(inserter.time, "sleep"):
            kb.is_pressed.return_value = False
            inserter.insert_text("Hi", False, press_enter=True)
            self.assertEqual([c.args[0] for c in kb.send.call_args_list], ["ctrl+v", "enter"])


if __name__ == "__main__":
    unittest.main()
