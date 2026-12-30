"""研究档案的公共读写格式。"""

import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def pack(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def hashes(paths):
    return {str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in sorted(paths)}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def reconcile(expected, actual, label):
    want, got = Counter(expected), Counter(actual)
    duplicates = [k for k, n in got.items() if n > 1]
    require(all(n == 1 for n in want.values()), f"{label} 预期主键重复")
    require(
        want == got and not duplicates,
        f"{label} 缺少 {list(want - got)[:3]}，额外 {list(got - want)[:3]}，重复 {duplicates[:3]}",
    )


def group_rows(rows, fields):
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row[f] for f in fields)].append(row)
    return groups


def rows(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))


def encode(table):
    buf = io.StringIO()
    fields = list(dict.fromkeys(k for r in table for k in r))
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(table)
    return buf.getvalue().encode()
