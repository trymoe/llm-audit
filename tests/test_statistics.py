import json
import re
import unittest

from scipy.stats import binom

from fidelity_audit.calibrated import CALIBRATION_ERROR, LONG_LOOKS, SHORT_LOOKS, make_probe, reject, score, upper_failure_probability


class CalibratedTests(unittest.TestCase):
    def test_exact_calibration_undercoverage(self):
        for n in (8, 64, 256):
            upper = [upper_failure_probability(k, n) for k in range(n + 1)]
            for p in (0.001, 0.01, 0.05, 0.2, 0.5, 0.99):
                violation = sum(float(binom.pmf(k, n, p)) for k in range(n + 1) if upper[k] < p)
                self.assertLessEqual(violation, CALIBRATION_ERROR + 1e-12)

    def test_exact_any_look_false_alarm_probability(self):
        for looks in (SHORT_LOOKS, LONG_LOOKS):
            thresholds = dict(looks)
            for ceiling in (0.005, 0.03, 0.15, 0.5, 1.0):
                alive = {0: 1.0}
                rejected = 0.0
                for n in range(1, looks[-1][0] + 1):
                    updated = {}
                    for failures, probability in alive.items():
                        updated[failures] = updated.get(failures, 0) + probability * (1 - ceiling)
                        updated[failures + 1] = updated.get(failures + 1, 0) + probability * ceiling
                    alive = {}
                    for failures, probability in updated.items():
                        if n in thresholds and reject(failures, n, ceiling, thresholds[n])[0]:
                            rejected += probability
                        else:
                            alive[failures] = probability
                self.assertLessEqual(rejected, sum(budget for _, budget in looks) + 1e-12)
                self.assertAlmostEqual(rejected + sum(alive.values()), 1.0)

    def test_complete_audit_error_budget_is_one_percent(self):
        total = 2 * CALIBRATION_ERROR + sum(b for _, b in SHORT_LOOKS) + sum(b for _, b in LONG_LOOKS)
        self.assertAlmostEqual(total, 0.01)

    def test_scoring_requires_exact_integer_array_and_rejects_failed_calls(self):
        expected = [312543, -4, 8]
        self.assertEqual(score({"text": json.dumps(expected)}, expected), 1)
        self.assertEqual(score({"text": '```json\n' + json.dumps(expected) + '\n```'}, expected), 1)
        for text in ('[312543, -4]', '[312543, -4, 8, 0]', '[312543, -4, 8.0]', 'true', 'The answer is [312543, -4, 8]'):
            self.assertEqual(score({"text": text}, expected), 0)
        self.assertEqual(score({"text": json.dumps(expected), "error": "timeout"}, expected), 0)
        self.assertEqual(score({"text": 'Calculation\nANSWER: -3'}, [-3]), 1)
        self.assertEqual(score({"text": 'ANSWER: -3\nANSWER: -3'}, [-3]), 0)
        self.assertEqual(score({"text": 'ANSWER: [1]\nANSWER: [2]'}, [2]), 0)

    def test_tasks_are_fresh_reproducible_and_cover_truncation(self):
        a = make_probe(10, 2, "short", 3)
        self.assertEqual(a, make_probe(10, 2, "short", 3))
        self.assertNotEqual(a, make_probe(11, 2, "short", 3))
        self.assertEqual(len(a["expected"]), 1)
        value = int(re.search(r'Start with (\d+)', a['prompt'])[1])
        for operation, amount in re.findall(r'(add|take away|multiply by) (\d+)', a['prompt']):
            n = int(amount)
            value = value + n if operation == 'add' else value - n if operation == 'take away' else value * n
        self.assertEqual(a['expected'], [value])
        long = make_probe(10, 2, "long", 3)
        self.assertGreater(len(long["prompt"]), 36000)
        self.assertNotIn(str(long["expected"][0]), long["prompt"][-32000:])

    def test_invalid_observations_and_thresholds(self):
        for args in ((-1, 1), (2, 1), (0, 0)):
            with self.assertRaises(ValueError):
                upper_failure_probability(*args)
        with self.assertRaises(ValueError):
            reject(1, 0, 0.1, 0.01)
        self.assertFalse(reject(2, 2, 1, 0.01)[0])
        self.assertTrue(reject(1, 1, 0, 0.01)[0])


if __name__ == "__main__":
    unittest.main()
