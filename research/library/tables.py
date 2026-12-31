"""冻结文件、历史表和既有跨表复核。参考文件变化不等于冻结证据损坏。"""

import csv
from pathlib import Path
import subprocess
import sys

# 只允许执行已审阅的独立核对程序，不能根据数据清单选择脚本。
VERIFY = "research/datasets/DS-S345-001/verify.py"
VERIFIED_SOURCE = "df466678169d37a25ac86cd30333ee54ec6183278607dd30755d79fedbd84050"
INPUTS = (
    "research/datasets/DS-S345-001/windows.csv",
    "research/datasets/DS-S345-001/sources.csv",
    "research/step3_confirmation/entries.csv",
    "research/step3_confirmation/signals.csv",
    "research/datasets/DS-EXIT-001-001/signals.csv",
    "output/entry_fills.csv",
    "output/fill_trades.csv",
    "output/breakeven_trades.csv",
)


def _cross_table(c, changed):
    info = c.coverage["cross_table"] = {"checked": 0, "failed": 0, "skipped": 0}
    missing = [k for k in INPUTS if k in changed or not c.digest(k)]
    if c.digest(VERIFY) != VERIFIED_SOURCE or missing:
        info.update(skipped=1, reason="脚本未确认或引用资料缺失、版本已变", inputs=missing)
        c.issue("CROSS_TABLE_SKIPPED", "DS-S345-001", VERIFY, info["reason"],
                "核对参考文件和程序版本，不能认定跨表已通过。", level="review")
        return
    try:
        result = subprocess.run([sys.executable, "-I", "-B", str(c.resolve(VERIFY))], cwd=c.root,
                                capture_output=True, encoding="utf-8", timeout=30)
    except (subprocess.TimeoutExpired, OSError) as exc:
        info.update(skipped=1, reason=str(exc))
        c.issue("VERIFY_BLOCKED", "DS-S345-001", VERIFY, str(exc), "核对解释器与文件。", level="blocked")
        return
    info.update(checked=1, result=result.stdout.strip())
    if result.returncode:
        info.update(failed=1, reason=result.stderr.strip()[-500:])
        c.issue("CROSS_TABLE", "DS-S345-001", VERIFY, "跨表关联不一致。", "追查输入、信号及成交的关联键。")


def _keys(c, name, spec, info):
    with c.resolve(name).open(encoding="utf-8-sig", newline="") as stream:
        records = csv.DictReader(stream, strict=True)
        if not set(spec["key"]).issubset(records.fieldnames or ()):
            raise ValueError("缺少登记的主键列")
        keys = [tuple(row[k] for k in spec["key"]) for row in records]
    info["rows"] += len(keys)
    if len(keys) != spec["rows"] or len(set(keys)) != len(keys):
        raise ValueError(f"预期 {spec['rows']} 行，实际 {len(keys)} 行，唯一主键 {len(set(keys))} 个")


def check(c):
    info = c.coverage["tables"] = {"checked": 0, "rows": 0, "failed": 0, "skipped": 0}
    changed = set()
    for ds, doc in c.datasets.items():
        tables = doc.get("tables", {})
        manifest = doc["path"]
        file_names = {Path(k).name for k in doc["files"]}
        for extra in sorted(tables.keys() - file_names):
            c.issue("TABLE_MISSING", ds, manifest, f"{extra} 不在文件清单。", "核对数据登记和实际表。")
        for path, expected in doc["files"].items():
            name = path if "/" in path else str(Path(manifest).parent / path)
            spec = tables.get(Path(name).name)
            if "tables" in doc and not spec:
                c.issue("TABLE_UNKNOWN", ds, name, "补录表没有主键和用途登记。", "检查 tables 字段。")
            scope = spec["topics"] if spec else [ds]
            actual = c.digest(name)
            if actual != expected:
                changed.add(name)
                c.issue("DATASET_FILE", ds, name, "冻结文件缺失或版本不同。", "核对数据版本或独立备份。",
                        scope=scope, expected=expected, actual=actual)
            if not spec:
                continue
            for topic in scope:
                if topic not in c.topics:
                    c.issue("TABLE_TOPIC", ds, name, f"引用专题 {topic} 缺失。", "核对表的专题归属。")
            if actual is None:
                info["skipped"] += 1
                continue
            info["checked"] += 1
            try:
                _keys(c, name, spec, info)
            except (csv.Error, ValueError, OSError) as exc:
                c.issue("TABLE_KEYS", ds, name, str(exc), "按表登记逐行检查主键。", scope=scope)
                info["failed"] += 1
        for name, expected in doc.get("reference_at_archive", {}).items():
            if c.digest(name) != expected:
                changed.add(name)
                c.issue("REFERENCE_DRIFT", ds, name, "补录时的参考版本与当前不同。", "复核引用范围。",
                        level="review")
    _cross_table(c, changed)
