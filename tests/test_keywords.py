import support  # noqa: F401  (first: it sets up the test settings)

import unittest

from rlib import keywords


class Words(unittest.TestCase):
    def test_identifiers_are_split_and_code_words_left_out(self):
        self.assertEqual(keywords.words("def flip_cluster(spinGrid, HTTPServer): return np.zeros(3)"),
                         ["flip", "cluster", "spin", "grid", "http", "server"])

    def test_the_same_word_once_and_in_order(self):
        self.assertEqual(keywords.terms("energy = magnetisation + energy"), ["energy", "magnetisation"])

    def test_names_with_accents_are_one_word(self):
        self.assertEqual(keywords.terms("Schrödinger equation, Rényi entropy"), ["schrödinger", "equation", "rényi", "entropy"])

    def test_question_words_are_left_out(self):
        self.assertEqual(keywords.terms("How does the cluster algorithm reduce critical slowing down?"),
                         ["cluster", "algorithm", "reduce", "critical", "slowing", "down"])


class Names(unittest.TestCase):
    def test_functions_and_classes_in_several_languages(self):
        for code, found in (
            ("def wolff_step(s, beta):\n    grow = helper(s)\n", {"wolff", "step"}),
            ("    async def relax_lattice(self):\n        pass\n", {"relax", "lattice"}),  # an indented selection
            ("class HeatBath:\n    pass\n", {"heat", "bath"}),
            ("double pair_energy(const Cell& c, int i) {\n  return lookup(c, i);\n}\n", {"pair", "energy"}),
            ("pure function kinetic_energy(v) result(e)\nend function\n", {"kinetic", "energy"}),
            ("function [q, r] = gram_schmidt(a)\nend\n", {"gram", "schmidt"}),  # MATLAB
            ("func (s *Solver) ConjugateGradient(x []float64) {\n}\n", {"conjugate", "gradient"}),  # Go
            ("bootstrap_mean <- function(x, n) {\n}\n", {"bootstrap", "mean"}),  # R
            ("propagate(x, t) = exp(-x^2 / t)\n", {"propagate"}),  # Julia
            ("const fourierStep = function (psi) {\n};\n", {"fourier", "step"}),
        ):
            self.assertEqual(keywords.names(code), found, code)

    def test_calls_are_not_definitions(self):
        self.assertEqual(keywords.names("x = relax(lattice)\nprint(energy(x))\nreturn finish(x)\n"), set())

    def test_the_name_of_the_file(self):
        self.assertEqual(keywords.names("", "C:\\work\\worm_algorithm.py"), {"worm", "algorithm"})
        self.assertEqual(keywords.names("", "src/test_utils.py"), set())  # says nothing about what is in it


class Spellings(unittest.TestCase):
    def test_british_and_american(self):
        for a, b in (("neighbour", "neighbor"), ("normalisation", "normalization"), ("discretised", "discretized"),
                     ("analyse", "analyze"), ("centre", "center"), ("modelling", "modeling"), ("behaviour", "behavior"),
                     ("grey", "gray")):
            self.assertIn(b, keywords.spellings(a))
            self.assertIn(a, keywords.spellings(b))

    def test_other_words_stay(self):
        for word in ("four", "hour", "error", "vector", "filter", "matrix", "lattice"):
            self.assertEqual(keywords.spellings(word), [word])

    def test_names_count_twice_in_the_query(self):
        self.assertEqual(keywords.fts_query(["flip", "neighbour"], twice={"flip"}),
                         '"flip" OR "flip" OR "neighbour" OR "neighbor"')
        self.assertEqual(keywords.fts_query([]), "")


if __name__ == "__main__":
    unittest.main()
