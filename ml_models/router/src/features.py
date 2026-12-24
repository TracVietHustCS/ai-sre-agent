"""Versioned conservative text evidence extractor derived from TASK_ML_ROUTER.

Only text enters this module. Unknown event/resource counts remain None.
Patterns are weak evidence, not validated root-cause diagnoses.
"""
import math
import re

FEATURE_VERSION = "router_text_v1"
NORMALIZATION_VERSION = "collapse_whitespace_v1"
FEATURE_COLUMNS = [
    "classifier_label", "classifier_confidence", "confidence_margin",
    "prediction_entropy", "n_events", "n_warnings", "n_resources",
    "text_length", "n_error_patterns", "has_explicit_error",
]

# (ID, family, expression, required line context, explicit)
PATTERNS = [
    ("image_missing", "IMAGE_NOT_FOUND", r"manifest unknown|manifest for .+ not found|repository .+ does not exist", r"image|pull|registry|manifest", True),
    ("image_auth", "IMAGE_PULL_AUTH", r"unauthorized|authentication required|pull access denied|denied: requested access", r"image|pull|registry", True),
    ("command_exec", "BAD_COMMAND_OR_ARGS", r"exec:.+executable file not found|exec format error", r"exec|container", True),
    ("command_flag", "BAD_COMMAND_OR_ARGS", r"unknown flag|unrecognized (?:option|argument)", r"command|args|container|exec", True),
    ("config_missing", "MISSING_CONFIG", r"configmaps?\b.{0,200}not found|couldn't find key .+ in ConfigMap", None, True),
    ("secret_missing", "MISSING_SECRET", r"secrets?\b.{0,200}not found|couldn't find key .+ in Secret", None, True),
    ("probe_context", "PROBE_FAILURE", r"(?:Liveness|Readiness|Startup) probe failed", None, False),
    ("probe_explicit", "PROBE_FAILURE", r"probe failed.{0,300}(?:statuscode: [45]\d\d|HTTP probe failed with statuscode|executable file not found|connection refused)", None, True),
    ("oom_reason", "OOM_KILLED", r"\bReason\s*:\s*OOMKilled\b", None, True),
    ("memory_pressure", "CPU_OR_MEMORY_PRESSURE", r"\bMemoryPressure\s*(?::|=|\s)\s*True\b|\bnode (?:is |has )?(?:under |experiencing )memory pressure\b", None, True),
    ("cpu_throttling", "CPU_OR_MEMORY_PRESSURE", r"\bCPU (?:is |was )?(?:being )?throttl(?:ed|ing)\b", None, True),
    ("scheduling", "SCHEDULING_CONSTRAINT", r"didn't match.{0,100}(?:affinity|selector)|untolerated taint|insufficient (?:cpu|memory|ephemeral-storage)", r"FailedScheduling|scheduling|nodes?", True),
    ("pvc_missing", "VOLUME_MOUNT_OR_PVC", r"persistentvolumeclaims?\b.{0,150}not found|unbound immediate PersistentVolumeClaims", None, True),
    ("mount_cause", "VOLUME_MOUNT_OR_PVC", r"(?:mount|attach).{0,200}(?:permission denied|no such file or directory|access denied by server|wrong fs type)", None, True),
    ("service_selector", "SERVICE_SELECTOR_OR_PORT", r"selector.{0,100}(?:does not match|doesn't match|mismatch)|targetPort.{0,100}(?:incorrect|wrong|mismatch|not found|does not match)", r"service|targetPort|endpoints?", True),
    ("dns_lookup", "DNS_FAILURE", r"lookup\s+\S+.{0,200}no such host|\bNXDOMAIN\b", r"lookup|dns|resolve|NXDOMAIN", True),
    ("policy_deny", "NETWORK_POLICY", r"(?:deny|denied|drop|dropped|blocked).{0,150}(?:networkpolicy|network policy|cilium|calico)|(?:networkpolicy|network policy|cilium|calico).{0,150}(?:deny|denied|drop|dropped|blocked)", None, True),
    ("rbac", "RBAC_FORBIDDEN", r"User\s+.+\s+cannot\s+.+\s+resource\s+", None, True),
    ("dependency", "APP_DEPENDENCY_FAILURE", r"(?:redis|postgres(?:ql)?|mysql|mongodb|kafka|database|dependency).{0,180}(?:connection refused|connection failed|authentication failed|could not connect)|(?:connection refused|could not connect).{0,180}(?:redis|postgres(?:ql)?|mysql|mongodb|kafka|database|dependency)", None, True),
]

# Explicit solution sections cannot be trusted as pre-route classifier input.
POST_ROUTE = re.compile(r"(?im)^\s*(?:#+\s*)?(?:fix(?:ed)?|resolution|solution|root cause|remediation|expected[_ ]label|ground[_ ]truth)\s*:|\bkubectl\s+(?:patch|apply|edit|delete|set|scale|rollout)\b")
IGNORE_LINE = re.compile(r"(?i)^\s*(?:#|//|source(?:_id)?\s*:|scenario_family\s*:|label\s*:)|\b(?:resolved|recovered|no longer|not observed)\b|MemoryPressure\s*[:=]?\s*False")


def normalize_text(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Expected nonempty text")
    return " ".join(text.split())


def classifier_features(classes, probabilities):
    p = [float(v) for v in probabilities]
    if len(classes) != len(p) or len(p) < 2 or len(set(classes)) != len(classes):
        raise ValueError("Invalid classifier class mapping")
    if any(not math.isfinite(v) or not 0 <= v <= 1 for v in p) or not math.isclose(sum(p), 1, abs_tol=1e-8):
        raise ValueError("Invalid probability distribution")
    order = sorted(range(len(p)), key=lambda i: p[i], reverse=True)
    return {"classifier_label": str(classes[order[0]]),
            "classifier_confidence": p[order[0]],
            "confidence_margin": p[order[0]] - p[order[1]],
            "prediction_entropy": -sum(v * math.log(v) for v in p if v > 0) / math.log(len(p))}


def event_counts(text):
    sections = re.findall(r"(?ims)^\s*Events\s*:\s*([^\n]*\n?(?:(?!^\S[^\n]*:\s*).*(?:\n|$))*)", text)
    if not sections:
        return None, None
    events, warnings = 0, 0
    for section in sections:
        if re.fullmatch(r"\s*<none>\s*", section, re.I):
            continue
        if not re.search(r"(?im)^\s*Type\s+Reason\s+", section):
            return None, None
        for line in section.splitlines():
            if re.match(r"\s*(Normal|Warning)\s+\S+", line):
                events += 1
                warnings += bool(re.match(r"\s*Warning\s", line))
    return events, warnings


def resource_count(text):
    # Count only fully named kind/namespace/name triples; no inferred defaults.
    resources = set()
    for block in re.split(r"\n\s*\n", text):
        fields = dict((k.lower(), v) for k, v in re.findall(r"(?im)^\s*(Kind|Name|Namespace):\s*(\S+)\s*$", block))
        if all(k in fields for k in ("kind", "name", "namespace")):
            resources.add((fields["kind"].lower(), fields["namespace"], fields["name"]))
    return len(resources) if resources else None


def extract_text_features(text):
    normalized = normalize_text(text)
    if POST_ROUTE.search(text):
        raise ValueError("POST_ROUTE_OR_ANSWER_MARKER")
    matches = []
    families = set()
    explicit = False
    for pattern_id, family, expression, context, is_explicit in PATTERNS:
        for line in text.splitlines():
            if IGNORE_LINE.search(line):
                continue
            if re.search(expression, line, re.I) and (context is None or re.search(context, line, re.I)):
                families.add(family)
                explicit |= is_explicit
                matches.append(pattern_id)
                break
    n_events, n_warnings = event_counts(text)
    return {"n_events": n_events, "n_warnings": n_warnings,
            "n_resources": resource_count(text), "text_length": len(normalized),
            "n_error_patterns": len(families), "has_explicit_error": explicit}, {
                "pattern_ids": matches, "matched_families": sorted(families)}
