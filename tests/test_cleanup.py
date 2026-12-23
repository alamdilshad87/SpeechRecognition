import unittest

from flow.cleanup import chat_style, clean, split_enter

CFG = {"remove_fillers": True}


class CleanupTest(unittest.TestCase):
    def check(self, raw, expected):
        self.assertEqual(clean(raw, CFG), expected)

    # learned fixes
    def test_learned_fix_applied_keeping_punctuation(self):
        cfg = {**CFG, "learned": {"the chat": "Tejas", "nazareth": "Nasreen"}}
        self.assertEqual(clean("myself the chat, from nazareth.", cfg),
                         "Myself Tejas, from Nasreen.")

    # repeats
    def test_repeated_word(self):
        self.check("I I think we should go.", "I think we should go.")

    def test_repeated_phrase(self):
        self.check("I want to I want to go home.", "I want to go home.")

    # false starts
    def test_false_start_to(self):
        self.check("I want to, I need to go home.", "I need to go home.")

    def test_false_start_modal(self):
        self.check("We should, we must leave now.", "We must leave now.")

    # corrections
    def test_correction_no(self):
        self.check("Let's meet Tuesday, no, Wednesday.", "Let's meet Wednesday.")

    def test_correction_no_wait_two_words(self):
        self.check("Meet at 3 pm, no wait, 4 pm.", "Meet at 4 pm.")

    def test_correction_sorry(self):
        self.check("Send it to John, sorry, to Mike.", "Send it to Mike.")

    def test_correction_i_mean(self):
        self.check("It costs 10, I mean, 20 dollars.", "It costs 20 dollars.")

    # must survive unchanged
    def test_unchanged_sentences(self):
        for s in ["I came, I saw, I conquered.", "No, I don't think so.",
                  "I know that that is true.", "He had had enough.",
                  "Sorry, I'm late.", "Yes, I mean it.",
                  "It was good, no doubt about it."]:
            with self.subTest(s=s):
                self.check(s, s)

    # existing behaviour
    def test_scratch_that(self):
        self.check("Um, hi Bob. Scratch that. Hi Rob.", "Hi Rob.")

    def test_fillers(self):
        self.check("So, um, I think, uh, it works.", "So I think it works.")


class SnippetTextTest(unittest.TestCase):
    def test_backslashes_are_typed_as_written(self):
        cfg = {"snippets": {"my folder": "C:\\Users\\me"}}
        self.assertEqual(clean("open my folder", cfg), "Open C:\\Users\\me")


class FinishingTouchesTest(unittest.TestCase):
    def test_press_enter_is_a_command_only_when_on(self):
        self.assertEqual(split_enter("See you soon. Press enter.", {"press_enter": True}), ("See you soon.", True))
        self.assertEqual(split_enter("See you soon. Press enter.", {}), ("See you soon. Press enter.", False))

    def test_press_enter_only_at_the_end(self):
        text = "Press enter to continue the setup."
        self.assertEqual(split_enter(text, {"press_enter": True}), (text, False))

    def test_chat_style_drops_the_last_full_stop(self):
        self.assertEqual(chat_style("On my way."), "On my way")
        self.assertEqual(chat_style("On my way. See you."), "On my way. See you")
        self.assertEqual(chat_style("Really?"), "Really?")
        self.assertEqual(chat_style("Wait..."), "Wait...")


if __name__ == "__main__":
    unittest.main()
