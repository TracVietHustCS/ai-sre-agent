"""D-008 exploratory normalization shared by training and saved inference pipeline."""


def normalize_texts(texts):
    """Collapse whitespace only; TF-IDF performs lowercase in the next step.

    Diagnostic tokens, negation, identifiers and numbers are retained.
    A batch is required so a bare string cannot silently become character samples.
    """
    if isinstance(texts, (str, bytes)):
        raise ValueError("Expected a batch of non-empty text strings")
    result = []
    for text in texts:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Each input must be a non-empty text string")
        result.append(" ".join(text.split()))
    return result
