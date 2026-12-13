import unittest

from flow.cleanup import clean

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


if __name__ == "__main__":
    unittest.main()
