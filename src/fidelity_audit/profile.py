import copy
import math

from .calibrated import CALIBRATION_ERROR, MARGIN, METHOD, PROBE_SETS, SHORT_LOOKS, upper_failure_probability, validate_parameters


ADAPTIVE_METHOD = "calibration_selected_sample_size_v1"


def minimum_all_failure_sample(ceiling, alpha, minimum=3, maximum=32):
    if not 0 <= ceiling <= 1 or not 0 < alpha < 1 or not 1 <= minimum <= maximum:
        raise ValueError("invalid sample-size specification")
    if ceiling == 1:
        return None
    n = minimum if ceiling == 0 else max(minimum, math.ceil(math.log(alpha) / math.log(ceiling)))
    while n <= maximum and ceiling ** n > alpha:
        n += 1
    return n if n <= maximum else None


def prepare_profile(profile):
    selected = copy.deepcopy(profile)
    n = minimum_all_failure_sample(profile["families"]["long"]["null_failure_ceiling"], 0.004)
    if n is None:
        raise ValueError("reference is too unreliable for the allowed long-probe budget; calibration records remain available")
    selected["long_looks"] = [[n, 0.004]]
    selected["adaptive_method"] = ADAPTIVE_METHOD
    selected["sample_size_rule"] = {"uses": "independent calibration only", "minimum": 3, "maximum": 32}
    validate_profile(selected)
    return selected


def validate_profile(profile):
    validate_parameters(profile["parameters"])
    if profile.get("method") != METHOD or profile.get("adaptive_method") != ADAPTIVE_METHOD:
        raise ValueError("audit requires a prepared profile from this package")
    if profile.get("margin") != MARGIN or profile.get("alpha_per_audit") != 0.01:
        raise ValueError("profile error budgets or margin were changed")
    if profile.get("calibration_delta_total") != 2 * CALIBRATION_ERROR or profile.get("online_alpha_total") != 0.008:
        raise ValueError("profile error budget allocation was changed")
    if profile.get("short_looks") != [list(look) for look in SHORT_LOOKS] and profile.get("short_looks") != SHORT_LOOKS:
        raise ValueError("profile short look schedule was changed")
    if type(profile.get("seed")) is not int or type(profile.get("bundle")) is not int or not 1 <= profile["bundle"] <= 16:
        raise ValueError("profile seed or task configuration is invalid")
    if profile.get("probe_set") not in PROBE_SETS:
        raise ValueError("profile probe set is invalid")
    if set(profile.get("families", {})) != {"short", "long"}:
        raise ValueError("profile requires both task families")
    for family in profile["families"].values():
        upper = upper_failure_probability(family["failures"], family["observations"])
        if not math.isclose(family["reference_failure_upper"], upper, rel_tol=1e-12, abs_tol=1e-15) or not math.isclose(family["null_failure_ceiling"], min(1.0, upper + MARGIN), rel_tol=1e-12, abs_tol=1e-15):
            raise ValueError("profile calibration statistics were changed")
    n = minimum_all_failure_sample(profile["families"]["long"]["null_failure_ceiling"], 0.004)
    if n is None or profile.get("long_looks") != [[n, 0.004]]:
        raise ValueError("profile long sample count does not match calibration")
