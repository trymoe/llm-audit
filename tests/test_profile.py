import unittest
import copy
import math

from scipy.stats import binom

from fidelity_audit.profile import minimum_all_failure_sample
from fidelity_audit.replay import same_looks


class AdaptiveSampleTests(unittest.TestCase):
    def test_replay_tolerates_numeric_roundoff_without_relaxing_decisions(self):
        original = [{"n": 8, "failures": 5, "p_value": 0.0001, "alpha": 0.0002, "alarm": True}]
        nearby = copy.deepcopy(original)
        nearby[0]["p_value"] = math.nextafter(0.0001, 1)
        self.assertTrue(same_looks(original, nearby))
        for key, value in (("n", 9), ("failures", 4), ("alarm", False), ("p_value", 0.001)):
            changed = copy.deepcopy(original)
            changed[0][key] = value
            self.assertFalse(same_looks(original, changed))

    def test_selected_size_is_minimal_and_can_reject(self):
        for ceiling in (0, .03, .12, .2324517888293697, .5, .7, .9, 1):
            n = minimum_all_failure_sample(ceiling, .004)
            if n is None:
                self.assertGreater(ceiling ** 32, .004)
                continue
            self.assertLessEqual(float(binom.sf(n - 1, n, ceiling)), .004)
            if n > 3:
                self.assertGreater(ceiling ** (n - 1), .004)

    def test_conditional_type_one_error_at_each_selected_size(self):
        for ceiling in (.01, .1, .2324517888293697, .4, .7):
            n = minimum_all_failure_sample(ceiling, .004)
            for true_p in (0, ceiling / 2, ceiling):
                error = sum(float(binom.pmf(k, n, true_p)) for k in range(n + 1) if binom.sf(k - 1, n, ceiling) <= .004)
                self.assertLessEqual(error, .004 + 1e-12)


if __name__ == '__main__':
    unittest.main()
