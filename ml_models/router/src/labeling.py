"""User-approved three-condition weak labels; no LLM outcome claims."""
import math
from numbers import Integral, Real

LABEL_THRESHOLD = 0.8
LABEL_METHOD = "multi_condition_heuristic_v1"


def generate_routing_label(sample, confidence_threshold=LABEL_THRESHOLD):
    if not isinstance(confidence_threshold, Real) or isinstance(confidence_threshold, bool) or not 0 <= confidence_threshold <= 1:
        raise ValueError("Invalid label confidence threshold")
    confidence = sample.get("classifier_confidence")
    count = sample.get("n_error_patterns")
    explicit = sample.get("has_explicit_error")
    if explicit is True and isinstance(count, Integral) and count == 0:
        raise ValueError("Explicit evidence must belong to a matched family")
    reasons = []
    if (not isinstance(confidence, Real) or isinstance(confidence, bool)
            or not math.isfinite(confidence) or not 0 <= confidence <= 1):
        reasons.append("INVALID_OR_MISSING_CONFIDENCE")
    elif confidence < confidence_threshold:
        reasons.append("LOW_CONFIDENCE")
    if not isinstance(count, Integral) or isinstance(count, bool) or count < 0:
        reasons.append("INVALID_OR_MISSING_PATTERN_COUNT")
    elif count == 0:
        reasons.append("NO_ERROR_PATTERN")
    elif count > 1:
        reasons.append("MULTIPLE_ERROR_PATTERNS")
    if explicit is False:
        reasons.append("NO_EXPLICIT_ERROR")
    elif explicit is not True:
        reasons.append("INVALID_OR_MISSING_EXPLICIT_ERROR")
    return (0, reasons) if reasons else (1, ["ALL_CONDITIONS_MET"])
