import unittest

from slugs.core import slugify


class SlugifyTests(unittest.TestCase):
    def test_words_are_joined_with_hyphens(self):
        self.assertEqual(slugify("Hello, World!"), "hello-world")

    def test_digits_are_kept(self):
        self.assertEqual(slugify("Top 10"), "top-10")


if __name__ == "__main__":
    unittest.main()
