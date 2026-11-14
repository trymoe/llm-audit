import hashlib
import re
from pathlib import Path


def parse_answer(text):
    matches = re.findall(r"(?im)^\s*ANSWER:\s*(-?\d+)\s*[.!]?\s*$", text)
    if len(matches) != 1:
        return None
    return int(matches[0])


def digest_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
