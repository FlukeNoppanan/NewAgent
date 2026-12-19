"""Reject exact restatements of the objective or the input envelope."""

import json
import re
from unicodedata import normalize


def _text(value):
    return " ".join(normalize("NFKC", value).strip().strip('`"\'“”‘’').casefold().split())


_FAILURE_CLAIM = re.compile(
    r"\b(?:this|the\s+(?:current|overall|actual)|agenttree(?:'s)?)\s+(?:run|execution)\s+"
    r"(?:(?:has|was|is|ultimately)\s+)*(?:failed|unsuccessful)\b"
    r"|\b(?:final|runtime|execution|run)\s+status\b[^\n.!?]{0,80}[:=]\s*failed\b"
    r"|(?:การรัน|การดำเนินงาน)(?:นี้|ทั้งหมด)\s*(?:ล้มเหลว|ไม่สำเร็จ)",
    re.IGNORECASE | re.MULTILINE,
)


def claims_runtime_failure(output: str) -> bool:
    """Identify explicit overall run claims while leaving scoped findings intact."""
    prose = re.sub(r"(?ms)^\s*(?:```|~~~).*?^\s*(?:```|~~~)[^\n]*", "", output)
    prose = re.sub(r"(?m)^\s*>[^\n]*", "", prose).replace("`", "").replace("**", "")
    return bool(_FAILURE_CLAIM.search(prose) or re.match(r"\s*status\s*[:=]\s*failed\b", prose, re.I))


def deliverable(output, task):
    if not isinstance(output, str) or not output.strip():
        return False
    originals = {_text(task.objective)}
    originals.update(_text(value) for key in ("input", "current_request")
                     if isinstance(value := task.context.data.get(key), str) and value.strip())
    if _text(output) in originals:
        return False
    try:
        value = json.loads(output.strip().removeprefix("```json").removesuffix("```").strip())
    except (ValueError, RecursionError):
        return True
    if isinstance(value, str):
        return bool(value.strip()) and _text(value) not in originals
    if value is None or value == [] or value == {}:
        return False
    if isinstance(value, dict):
        if value == task.context.data:
            return False
        if set(value) <= {"objective", "current_request", "input", "prompt", "request", "conversation", "attached_documents"}:
            return not any(isinstance(value.get(key), str) and _text(value[key]) in originals
                           for key in ("objective", "current_request", "input", "prompt", "request"))
    return True
