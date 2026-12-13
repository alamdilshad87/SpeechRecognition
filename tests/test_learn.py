import unittest

from flow.learn import edit_fixes

PASTED = "Myself the chat. I just graduated from Nazareth college."


class EditFixes(unittest.TestCase):
    def test_learns_a_name_fix(self):
        before = "Hi all. " + PASTED + " Bye"
        after = "Hi all. Myself Tejas. I just graduated from Nazareth college. Bye"
        self.assertEqual(edit_fixes(PASTED, before, after), [("the chat", "Tejas")])

    def test_learns_two_fixes(self):
        after = "Myself Tejas. I just graduated from Nasreen college."
        self.assertEqual(edit_fixes(PASTED, PASTED, after),
                         [("the chat", "Tejas"), ("nazareth", "Nasreen")])

    def test_pasted_text_not_in_box(self):
        self.assertEqual(edit_fixes(PASTED, "something else", "something elsewhere"), [])

    def test_changes_outside_pasted_text_ignored(self):
        before = "Dear Sam, " + PASTED
        after = "Dear Samuel, " + PASTED
        self.assertEqual(edit_fixes(PASTED, before, after), [])

    def test_rewrite_is_not_learned(self):
        after = "Me Tejas here. I recently finished at Nasreen school today."
        self.assertEqual(edit_fixes(PASTED, PASTED, after), [])

    def test_unrelated_word_is_not_learned(self):
        after = "Myself the chat. I just graduated from Delhi college."
        self.assertEqual(edit_fixes(PASTED, PASTED, after), [])

    def test_case_only_change_is_not_learned(self):
        after = "myself the chat. I just graduated from Nazareth College."
        self.assertEqual(edit_fixes(PASTED, PASTED, after), [])

    def test_no_change(self):
        self.assertEqual(edit_fixes(PASTED, PASTED, PASTED), [])


if __name__ == "__main__":
    unittest.main()
