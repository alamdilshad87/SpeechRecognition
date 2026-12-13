import unittest

from flow.sounds import THRESHOLD, apply_terms, screen_terms, similarity, sound_key


class SoundKey(unittest.TestCase):
    def test_spelling_variants_share_a_key(self):
        self.assertEqual(sound_key("Priyanka"), sound_key("priyanca"))
        self.assertEqual(sound_key("Wispr"), sound_key("whisper"))

    def test_similarity_range(self):
        self.assertGreater(similarity("arjune", "Arjun"), 0.85)
        self.assertLess(similarity("market", "Mark"), THRESHOLD)


class ApplyTerms(unittest.TestCase):
    def fix(self, text, *terms):
        return apply_terms(text, list(terms))[0]

    def test_single_word_name(self):
        self.assertEqual(self.fix("I met arjune today", "Arjun"), "I met Arjun today")

    def test_two_heard_words_become_one_name(self):
        self.assertEqual(self.fix("call pre anka now", "Priyanka"), "call Priyanka now")

    def test_multi_word_term(self):
        self.assertEqual(self.fix("I love whisper flow a lot", "Wispr Flow"), "I love Wispr Flow a lot")

    def test_joined_term(self):
        self.assertEqual(self.fix("ask open ai about it", "OpenAI"), "ask OpenAI about it")

    def test_punctuation_kept(self):
        self.assertEqual(self.fix("Thanks, arjune.", "Arjun"), "Thanks, Arjun.")

    def test_reports_swaps(self):
        self.assertEqual(apply_terms("I met arjune", ["Arjun"])[1], [("arjune", "Arjun")])

    def test_same_word_is_not_recased(self):
        self.assertEqual(self.fix("I will go", "Will"), "I will go")

    def test_different_words_untouched(self):
        self.assertEqual(self.fix("go to the market", "Mark"), "go to the market")
        self.assertEqual(self.fix("see you on Sunday", "Monday"), "see you on Sunday")
        self.assertEqual(self.fix("it is the best", "Tejas"), "it is the best")

    def test_exact_word_is_not_merged_with_neighbour(self):
        self.assertEqual(self.fix("I work at microsoft", "Microsoft"), "I work at microsoft")

    def test_misheard_name_with_little_word(self):
        self.assertEqual(self.fix("my friend the jazz is here", "Tejas"), "my friend Tejas is here")

    def test_no_terms(self):
        self.assertEqual(apply_terms("hello there", []), ("hello there", []))


class ScreenTerms(unittest.TestCase):
    def test_picks_name_like_words(self):
        text = ("Hello team. Yesterday I spoke with Priyanka about the OpenAI deal. "
                "We use Wispr Flow daily. Is it ok? Sure.")
        terms = screen_terms(text)
        for t in ("Priyanka", "OpenAI", "Wispr Flow"):
            self.assertIn(t, terms)
        for t in ("Hello", "Yesterday", "Is", "Sure", "We"):
            self.assertNotIn(t, terms)

    def test_short_and_empty(self):
        self.assertEqual(screen_terms(""), [])
        self.assertNotIn("Al", screen_terms("then Al said hi"))


if __name__ == "__main__":
    unittest.main()
