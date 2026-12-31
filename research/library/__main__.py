"""独立的只读入口，绝不调用 run 或 rebuild。"""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def options(args):
    parser = Parser(prog="python -B -m research.library", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, title in (("doctor", "跨目录和历史核对"), ("handoff", "按问题或编号接手"),
                        ("impact", "查询依赖与影响路径")):
        p = commands.add_parser(name, help=title)
        if name != "doctor":
            p.add_argument("query", help="专题或问题" if name == "handoff" else "相对路径或编号")
        p.add_argument("--base", default="HEAD", help="上次可信的 Git 提交，默认 HEAD")
        p.add_argument("--format", choices=["json", "markdown"], default="markdown")
    return parser.parse_args(args)


def overview(result, coverage):
    counts = result["counts"]
    history, tables, cross = (coverage[k] for k in ("history", "tables", "cross_table"))
    return "\n".join([
        "# 研究资料核对",
        "",
        " · ".join(f"{counts[key]} {label}" for key, label in (
            ("topics", "个专题"), ("decisions", "条决定"), ("datasets", "份数据定义"),
            ("experiments", "个实验"), ("runs", "次运行"))),
        "",
        f"- Git 基准　{result['base_commit'] or '无法取得，历史完整性未知'}",
        f"- 历史文件　核对 {history['checked']} 份，缺失或改写 {history['failed']} 份，"
        f"跳过 {history['skipped']} 项。",
        f"- 补录主键　检查 {tables['checked']} 张表、{tables['rows']} 行，"
        f"失败 {tables['failed']} 张，跳过 {tables['skipped']} 张。",
        f"- 跨表核对　{cross.get('reason') or cross.get('result')}",
        "- 仅检查现存文件、引用和历史版本，未重跑外部行情。",
    ])


def run(opts):
    from . import audit, view_check, relations, tables
    from .scan import scan

    c = scan(ROOT)
    audit.audit(c, opts.base)
    tables.check(c)
    relations.check(c)
    home = view_check.check(c)
    counts = {k: len(getattr(c, k)) for k in ("topics", "decisions", "datasets", "experiments", "runs")}
    if opts.command == "doctor":
        result = dict(counts=counts, home=home, base_commit=c.base_commit, drift=c.drift)
    else:
        if opts.command == "handoff":
            from .handoff import handoff, related, render
            result = handoff(c, opts.query)
            scope = related(c, result["topic"]["id"]) if result.get("topic") else set()
        else:
            from .impact import impact, render
            result = impact(c, opts.query)
            scope = {opts.query}
            for path in result.get("paths", []):
                scope.update(path["nodes"])
        c.issues = [i for i in c.issues if scope.intersection(i["scope"]) or
                    i["path"] in scope or i["subject"] == "history" or i["level"] == "blocked"]
    if any(i["level"] == "blocked" for i in c.issues):
        code = 4
    elif result.get("matched") is False:
        code = 2
    else:
        code = int(any(i["level"] == "error" for i in c.issues))
    text = ""
    if opts.format == "markdown":
        text = overview(result, c.coverage) if opts.command == "doctor" else render(result)
    return result, c.issues, c.coverage, code, text


def main(args):
    cmd = args[0] if args else ""
    as_json = "--format=json" in args or any(a == "--format" and b == "json" for a, b in zip(args, args[1:]))
    try:
        opts = options(args)
    except ValueError as exc:
        code, message, action = 2, str(exc), "用 --help 查看参数。"
    else:
        cmd = opts.command
        as_json = opts.format == "json"
        try:
            result, issues, coverage, code, text = run(opts)
        except (ImportError, OSError) as exc:
            code, message, action = 4, str(exc), "检查工作区读权限和 requirements-research.txt 依赖。"
        else:
            return emit(cmd, result, issues, coverage, code, text, as_json)
    issue = dict(level="usage" if code == 2 else "blocked", code="USAGE" if code == 2 else "BLOCKED",
                 subject=cmd, message=message, action=action, scope=[], path="")
    return emit(cmd, {}, [issue], {}, code, "", as_json)


def diagnostics(issues):
    """按用途合并相同版本提醒，逐次的路径和依据保留在 JSON。"""
    drift = {}
    for i in issues:
        if i["code"] == "VERSION_DRIFT":
            files = i["changed"]
            label = "依赖包版本" if isinstance(files, dict) else "、".join(files)
            drift.setdefault((i["role"], label), set()).add(i["subject"])
    if drift:
        print("\n## 版本待复核\n")
        for (role, label), keys in drift.items():
            names = sorted({key.split("/")[0] for key in keys})
            print(f"- {label}（{role}）与 {'、'.join(names)} 的 {len(keys)} 次运行记录不同。")
    for level, title in (("blocked", "执行受阻"), ("usage", "命令用法"), ("error", "证据或引用错误"),
                         ("release", "移交风险"), ("review", "需要复核"), ("view", "页面差异")):
        group = [i for i in issues if i["level"] == level and i["code"] != "VERSION_DRIFT"]
        if group:
            print(f"\n## {title}\n")
            for i in group:
                print(f"- {i['subject']}　{i['message']}　{i['action']}　{i['path']}")


def emit(cmd, result, issues, coverage, code, text, as_json):
    if as_json:
        print(json.dumps(dict(schema_version=1, command=cmd, result=result, issues=issues,
                              coverage=coverage, exit_code=code), ensure_ascii=False, indent=2, allow_nan=False))
    else:
        print(text)
        diagnostics(issues)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
