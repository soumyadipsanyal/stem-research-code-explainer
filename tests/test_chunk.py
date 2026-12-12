import support  # noqa: F401  (first: it sets up the test settings)

import unittest

from rlib.chunk import chunk_pages
from rlib.convert import Page

BOOK = [
    Page(10, "# 2 Sampling\n\n## 2.1 Direct sampling\n\n"
         + "Throw points into a square and count the hits inside the circle. " * 6
         + "\n\n$$\\pi \\approx 4 N_{hits} / N \\tag{2.1}$$\n"),
    Page(11, "## 2.2 Markov chains\n\n"
         + "A chain moves from state to state, and detailed balance fixes its acceptance rule. " * 5
         + "\n\n```\nprocedure markov-step\n    propose a move\n    accept it with the Metropolis rule\n```\n\n"
         + "**Algorithm 2.1** markov-step. One step of the chain.\n\n"
         + "After the algorithm box, the section goes on about step sizes and acceptance rates. " * 5),
]


class Sections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chunks = chunk_pages(BOOK, max_chars=1500)

    def test_numbered_sections_and_pages(self):
        first = self.chunks[0]
        self.assertEqual(first.section, "2.1")
        self.assertEqual(first.heading_path, "2 Sampling > 2.1 Direct sampling")
        self.assertEqual((first.page_start, first.page_end), (10, 10))
        self.assertIn("eq. (2.1)", first.labels)

    def test_an_algorithm_box_is_its_own_chunk(self):
        algo = [c for c in self.chunks if c.heading_path.endswith("Algorithm 2.1 markov-step")]
        self.assertEqual(len(algo), 1)
        self.assertEqual(algo[0].section, "2.2")
        self.assertIn("procedure markov-step", algo[0].text)
        self.assertIn("Algorithm 2.1", algo[0].labels)
        self.assertNotIn("detailed balance", algo[0].text)  # the prose before the box is a chunk of its own

    def test_text_after_the_box_stays_in_its_section(self):
        last = self.chunks[-1]
        self.assertEqual(last.section, "2.2")
        self.assertIn("After the algorithm box", last.text)
        self.assertEqual(last.heading_path, "2 Sampling > 2.2 Markov chains")

    def test_a_caption_of_two_lines_at_the_end_of_a_page(self):
        box = "```\nprocedure walk\n    take a step\n```\n\nAlgorithm 3.1 walk. One walk\non the line."
        chunks = chunk_pages([Page(5, "## 3.1 Walks\n\n" + box), Page(6, "Most walks come back. " * 20)])
        self.assertEqual([c.heading_path for c in chunks], ["3.1 Walks > Algorithm 3.1 walk", "3.1 Walks"])
        self.assertTrue(chunks[0].text.endswith("One walk\non the line."), chunks[0].text)
        self.assertEqual([(c.page_start, c.page_end) for c in chunks], [(5, 5), (6, 6)])


class LongSections(unittest.TestCase):
    def test_split_at_paragraphs_below_the_limit(self):
        para = "word " * 100
        chunks = chunk_pages([Page(3, "## 3.1 A long section\n\n" + "\n\n".join([para] * 10))], max_chars=1500)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c.text) <= 1500 for c in chunks))
        self.assertTrue(all(c.section == "3.1" for c in chunks))

    def test_display_maths_is_never_split(self):
        body = "\n\n".join(["Some words before the formula. " * 10, "$$\na = b + c", "d = e + f",
                            "g = h + i\n$$", "Some words after it. " * 10])
        chunks = chunk_pages([Page(1, "## 4.1 Formulas\n\n" + body)], max_chars=300)
        self.assertTrue(all(c.text.count("$$") % 2 == 0 for c in chunks), [c.text for c in chunks])


if __name__ == "__main__":
    unittest.main()
