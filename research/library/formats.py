"""研究文件格式。编号、引用和键的歧义不能依靠读取顺序解决。"""

import json
import re
from datetime import date, datetime

import yaml


def unique(pairs):
    obj = {}
    for key, value in pairs:
        if not isinstance(key, str) or not key or key in obj:
            raise ValueError(f"无效或重复的键 {key!r}")
        obj[key] = value
    return obj


class _Header(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        return unique(self.construct_pairs(node, deep=deep))


def _invalid(value):
    raise ValueError(f"无效的 JSON 数字 {value}")


def load_json(path):
    return loads(path.read_text(encoding="utf-8-sig"))


def loads(text):
    obj = json.loads(text, object_pairs_hook=unique,
                     parse_constant=_invalid)
    if not isinstance(obj, dict):
        raise ValueError("需要 JSON 对象")
    return obj


def fields(obj, names, kind=str):
    for name in names.split():
        if not isinstance(obj.get(name), kind) or (kind is str and not obj[name].strip()):
            raise ValueError(f"缺少或无效的字段 {name}")


def strings(values, key):
    if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError(f"{key} 必须为字符串列表")


def validate_dataset(doc):
    fields(doc, "id")
    hashes(doc.get("files"), "files")
    if "parent" in doc:
        fields(doc, "parent")
    for key in ("selection", "reference_at_archive", "tables"):
        if key in doc:
            fields(doc, key, dict)
    for name, spec in doc.get("tables", {}).items():
        if not isinstance(spec, dict) or not isinstance(spec.get("rows"), int) or spec["rows"] < 0:
            raise ValueError(f"{name} 的表结构或行数无效")
        for attr in ("key", "topics"):
            strings(spec.get(attr), f"{name}.{attr}")
            if not spec[attr]:
                raise ValueError(f"{name}.{attr} 不能为空")


def header(path, topic):
    text = path.read_text(encoding="utf-8-sig")
    parts = re.split(r"^---[ \t]*$", text, maxsplit=2, flags=re.M)
    if len(parts) != 3 or parts[0].strip():
        raise ValueError("缺少完整的 YAML 头部")
    doc = yaml.load(parts[1], Loader=_Header)
    if not isinstance(doc, dict):
        raise ValueError("头部须为映射")
    fields(doc, "id title")
    stamp = "updated" if topic else "date"
    doc[stamp] = date.fromisoformat(str(doc.get(stamp))).isoformat()
    if topic:
        if str(doc.get("step")) not in {"0", "1", "2", "3", "4", "5", "exit"}:
            raise ValueError("step 必须是 0 至 5 或 exit")
        fields(doc, "research_status decision_status implementation_status reproduction effect_validation")
        if doc["reproduction"] not in ("L1", "L2", "L3", "L4"):
            raise ValueError("reproduction 无效")
        fields(doc, "depends_on", dict)
        for role in {"theory", "calculation", "decision", *doc["depends_on"]}:
            strings(doc["depends_on"].get(role), f"depends_on.{role}")
        if doc["decision_status"] == "已采纳":
            doc["decision_status"] = "用户采纳"
        if doc["decision_status"] not in ("未决定", "用户采纳", "否决", "已被替代"):
            raise ValueError("decision_status 无效")
        strings(doc.get("experiments"), "experiments")
        strings(doc.get("aliases", []), "aliases")
        if "summary" in doc:
            fields(doc, "summary")
    else:
        fields(doc, "status")
        strings(doc.get("topics"), "topics")
        for key in ("applies_to", "supersedes", "effective_refs"):
            strings(doc.get(key, []), key)
    doc["body"] = parts[2].strip()
    return doc


def hashes(obj, label):
    if not isinstance(obj, dict) or not obj or any(
        not isinstance(v, str) or not re.fullmatch("[0-9a-f]{64}", v) for v in obj.values()
    ):
        raise ValueError(f"{label} 缺少有效的文件摘要")
    return obj


def timestamp(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("时刻需要注明时区")
    return stamp


def evidence_valid(c, refs):
    hashes(refs, "evidence_refs")
    for path in refs:
        c.resolve(path)
    c.required.update(refs)
    return all(c.digest(path) == digest for path, digest in refs.items())
