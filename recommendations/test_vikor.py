import unittest
from unittest.mock import patch

import numpy as np
import pyomo.environ as pyo

from recommendations.domain.vikor import rank_vikor


class VikorReferenceTests(unittest.TestCase):
    def book_example(self, fifth_row):
        matrix = [[8, 7, 2, 1], [5, 3, 7, 5], [7, 5, 6, 4], [9, 9, 7, 3],
                  fifth_row, [6, 9, 5, 4]]
        return rank_vikor(range(1, 7), matrix, [4, 3, 1, 2], ["max"] * 4, .625)

    def check_scores(self, result, s, r, q):
        for field, expected in (("s", s), ("r", r), ("q", q)):
            with self.subTest(field=field):
                np.testing.assert_allclose(getattr(result, field), expected, atol=1e-7, rtol=0)

    def test_book_original_acceptable_advantage_and_stability(self):
        result = self.book_example([11, 10, 3, 7])
        self.check_scores(result,
                          [.62857143, .76666667, .60095238, .30952381, .08, .51619048],
                          [.2, .4, .26666667, .13333333, .08, .33333333],
                          [.63993152, 1, .69291782, .27141123, 0, .69389303])
        np.testing.assert_array_equal(result.best, [11, 10, 7, 7])
        np.testing.assert_array_equal(result.worst, [5, 3, 2, 1])
        self.assertEqual(result.rank_s, (5, 4, 6, 3, 1, 2))
        self.assertEqual(result.rank_r, (5, 4, 1, 3, 6, 2))
        self.assertEqual(result.rank_q, (5, 4, 1, 3, 6, 2))
        self.assertEqual((result.dq, result.c1, result.c2), (.2, True, True))
        self.assertEqual(result.compromise_ids, (5,))

    def test_book_modified_only_stability(self):
        result = self.book_example([1, 1, 3, 7])
        self.check_scores(result, [.425, .49166667, .37, .13333333, .78, .29],
                          [.2, .225, .15, .13333333, .4, .15],
                          [.37564433, .47523357, .25217461, 0, 1, .17485503])
        self.assertEqual(result.rank_s, (4, 6, 3, 1, 2, 5))
        self.assertEqual(result.rank_r, (4, 3, 6, 1, 2, 5))
        self.assertEqual(result.rank_q, (4, 6, 3, 1, 2, 5))
        self.assertEqual((result.dq, result.c1, result.c2), (.2, False, True))
        self.assertEqual(result.compromise_ids, (4, 6))

    def test_seven_criteria(self):
        matrix = np.array([[100, 5, 100, 900, 60, 0, 1],
                           [500, 3, 0, 100, 0, 4, 5],
                           [300, 4, 50, 500, 30, 2, 3]])
        weights = np.array([4., 2., 2., 1., 1., 1., 1.])
        original_matrix, original_weights = matrix.copy(), weights.copy()
        result = rank_vikor([10, 20, 30], matrix, weights,
                            ["min", "max", "max", "min", "min", "max", "max"])
        np.testing.assert_array_equal(matrix, original_matrix)
        np.testing.assert_array_equal(weights, original_weights)
        np.testing.assert_array_equal(result.matrix, matrix)
        np.testing.assert_allclose(result.weights, weights / 12)
        np.testing.assert_array_equal(result.best, [100, 5, 100, 100, 0, 4, 5])
        np.testing.assert_array_equal(result.worst, [500, 3, 0, 900, 60, 0, 1])
        expected = np.array([[0, 0, 0, 2, 2, 2, 2], [8, 4, 4, 0, 0, 0, 0],
                             [4, 2, 2, 1, 1, 1, 1]]) / 24
        np.testing.assert_allclose(result.deviations, expected)
        self.check_scores(result, [1/3, 2/3, 1/2], [1/12, 1/3, 1/6], [0, 1, 5/12])
        for ranking in (result.rank_s, result.rank_r, result.rank_q):
            self.assertEqual(ranking, (10, 30, 20))
        self.assertEqual(result.compromise_ids, (10, 30))


class VikorSolverTests(unittest.TestCase):
    def test_solver_finds_each_rows_maximum_in_one_run(self):
        solver = pyo.SolverFactory("highs")
        with patch("recommendations.domain.vikor.pyo.SolverFactory", return_value=solver), \
                patch.object(solver, "solve", wraps=solver.solve) as solve:
            result = rank_vikor([1, 2, 3], [[0, 0], [1, 1], [.2, .8]], [2, 3], ["min", "max"])
        solve.assert_called_once()
        np.testing.assert_allclose(result.r, result.deviations.max(axis=1), atol=1e-12, rtol=0)

    @patch("recommendations.domain.vikor.pyo.SolverFactory")
    def test_missing_solver_cannot_silently_change_calculation(self, factory):
        factory.return_value.available.return_value = False
        with self.assertRaisesRegex(RuntimeError, "highspy"):
            rank_vikor([1], [[1]], [1], ["min"])

    @patch("recommendations.domain.vikor.pyo.SolverFactory")
    def test_rejects_nonoptimal_solution(self, factory):
        result = factory.return_value.solve.return_value
        result.solver.status = pyo.SolverStatus.warning
        result.solver.termination_condition = pyo.TerminationCondition.infeasible
        with self.assertRaisesRegex(RuntimeError, "infeasible"):
            rank_vikor([1, 2], [[1], [2]], [1], ["min"])


class VikorCompromiseTests(unittest.TestCase):
    def tradeoff(self, duplicate=False):
        rows = [[4, 0, 0], [2, 2, 2], [0, 2.5, 2], [0, 4, 0], [0, 0, 4]]
        if duplicate:
            rows.append(rows[2])
        return rank_vikor(range(len(rows)), rows, [1]*3, ["min"]*3)

    def test_only_advantage(self):
        result = self.tradeoff()
        np.testing.assert_allclose(result.q, [.5, .5, .25, .5, .5])
        self.assertEqual((result.c1, result.c2, result.compromise_ids), (True, False, (2, 0)))

    def test_neither_condition(self):
        result = self.tradeoff(duplicate=True)
        self.assertEqual((result.c1, result.c2, result.compromise_ids), (False, False, (2, 5)))

    def test_dq_boundary_and_tolerance(self):
        for delta, inside in [(-2e-12, True), (-.5e-12, False), (0, False), (2e-12, False)]:
            with self.subTest(delta=delta):
                q = .5 + delta
                result = rank_vikor([1, 2, 3], [[0], [q], [1]], [1], ["min"])
                self.assertEqual(result.c1, not inside)
                self.assertEqual(result.compromise_ids, (1, 2) if inside else (1,))
                # With a closer runner-up, compare the third candidate against DQ.
                result = rank_vikor(range(4), [[0], [.1], [1/3 + delta], [1]], [1], ["min"])
                self.assertEqual(result.compromise_ids, (0, 1, 2) if inside else (0, 1))

    def test_empty_and_single(self):
        empty = rank_vikor([], np.empty((0, 2)), [1, 3], ["min", "max"])
        self.assertEqual(empty.deviations.shape, (0, 2))
        for field in ("best", "worst", "s", "r", "q", "rank_s", "rank_r", "rank_q"):
            self.assertEqual(len(getattr(empty, field)), 0)
        single = rank_vikor([8], [[7, 9]], [1, 3], ["min", "max"])
        for values in (single.best, single.worst):
            np.testing.assert_array_equal(values, [7, 9])
        for values in (single.s, single.r, single.q):
            np.testing.assert_array_equal(values, [0])
        for result in (empty, single):
            self.assertEqual(result.compromise_ids, result.ids)
            self.assertEqual((result.c1, result.c2, result.dq), (None, None, None))

    def test_two_alternatives_and_inactive_criteria(self):
        result = rank_vikor([8, 2], [[5, 7, 0], [9, 7, 99]], [1, 3, 0], ["max"]*3)
        np.testing.assert_array_equal(result.deviations, [[.25, 0, 0], [0, 0, 0]])
        self.assertEqual((result.dq, result.c1, result.c2, result.compromise_ids),
                         (1, True, True, (2,)))

    def test_equal_scores_use_id(self):
        for ids in ([7, 2, 5], [5, 7, 2]):
            result = rank_vikor(ids, [[3]]*3, [1], ["max"])
            for ranking in (result.rank_s, result.rank_r, result.rank_q, result.compromise_ids):
                self.assertEqual(ranking, (2, 5, 7))
            self.assertEqual((result.c1, result.c2), (False, True))
            np.testing.assert_array_equal(result.q, [0, 0, 0])

    def test_constant_s_and_v_endpoints(self):
        for v in (0, .5, 1):
            result = rank_vikor([1, 2, 3], [[0, 1], [1, 0], [.5, .5]], [1, 1], ["min"]*2, v)
            np.testing.assert_array_equal(result.q, [1-v, 1-v, 0])
            self.assertTrue(result.c2)

    def test_constant_r(self):
        result = rank_vikor([1, 2, 3], [[0, 1], [1, 0], [1, 1]], [1, 1], ["min"]*2)
        np.testing.assert_array_equal(result.r, [.5]*3)
        np.testing.assert_array_equal(result.q, [0, 0, .5])

    def test_shared_r_minimum_counts_for_stability(self):
        rows = [[0, 2], [2, 0], [1, 1], [1, .5], [1.25, 0]]
        result = rank_vikor(range(5), rows, [1, 1], ["min"] * 2, v=.25)
        self.assertEqual(result.rank_q[0], 3)
        self.assertEqual(result.rank_s[0], 4)
        self.assertEqual(result.rank_r[:2], (2, 3))
        self.assertTrue(result.c2)

    def test_finite_extreme_values(self):
        large = np.finfo(float).max
        result = rank_vikor([1, 2], [[-large, large], [large, -large]],
                            [large, large], ["min", "max"])
        np.testing.assert_array_equal(result.q, [0, 1])
        np.testing.assert_array_equal(result.weights, [.5, .5])


class VikorValidationTests(unittest.TestCase):
    def test_invalid_inputs(self):
        valid = dict(ids=[1, 2], matrix=[[1], [2]], weights=[1], directions=["min"], v=.5)
        invalid = {
            "ids": [None, [1, 1], [1, None], [True, 2], [1.5, 2], [[1], [2]]],
            "matrix": [None, [], [1, 2], [[1]], [[1, 2], [3]], [[1], [None]],
                       [[1], ["2"]], [[1j], [2]], [[np.nan], [2]], [[np.inf], [2]],
                       np.ma.array([[0], [1]], mask=[[True], [False]])],
            "weights": [None, [], [[1]], [0], [-1], [np.nan], [np.inf], [None], ["1"]],
            "directions": [None, "min", [], ["up"], ["min", "max"]],
            "v": [None, -.01, 1.01, np.inf, np.nan, [.5], ".5"],
        }
        for field, cases in invalid.items():
            for value in cases:
                with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, field):
                    rank_vikor(**(valid | {field: value}))

    def test_validate_empty_input(self):
        for matrix, weights in [([], [1]), (np.empty((0, 2)), [0, 0]),
                                (np.empty((0, 0)), [])]:
            with self.subTest(weights=weights), self.assertRaises(ValueError):
                rank_vikor([], matrix, weights, ["min"] * len(weights))
