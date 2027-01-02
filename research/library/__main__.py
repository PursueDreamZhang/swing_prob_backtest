"""研究查询和离线目录同步，不调用 run 或 rebuild。"""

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
                        ("impact", "查询依赖与影响路径"), ("sync", "核对或写入离线目录")):
        p = commands.add_parser(name, help=title)
        if name == "sync":
            mode = p.add_mutually_exclusive_group(required=True)
            mode.add_argument("--check", action="store_true")
            mode.add_argument("--write", action="store_true")
        elif name != "doctor":
            p.add_argument("query", help="专题或问题" if name == "handoff" else "相对路径或编号")
        if name == "doctor":
            p.add_argument("--release", action="store_true", help="检查可移交性，必须显式传 --base")
        p.add_argument("--base", help="上次可信的 Git 提交，默认 HEAD")
        p.add_argument("--format", choices=["json", "markdown"], default="markdown")
    work = commands.add_parser("work", help="登记并行工作、交接或提交专题草稿")
    actions = work.add_subparsers(dest="action", required=True)
    start = actions.add_parser("start")
    save = actions.add_parser("save")
    for p in (start, save):
        p.add_argument("topic")
        p.add_argument("--format", choices=["json", "markdown"], default="markdown")
        p.add_argument("--experiment", action="append", default=[])
        p.add_argument("--next")
    start.add_argument("--owner", required=True)
    start.add_argument("--goal", required=True)
    save.add_argument("id")
    save.add_argument("--status", required=True, choices=("进行中", "暂停", "完成", "中断待核对"))
    save.add_argument("--draft", help="完整专题 Markdown 草稿的仓库相对路径")
    save.add_argument("--resolves", action="append", default=[], help="本次完成的草稿已人工合并的冲突工作号")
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
    from . import audit, view_check, relations, tables, reviews, work, usage
    from .scan import Catalog, scan

    if opts.command == "sync":
        from . import sync
        before = sync.fingerprints(Catalog(ROOT)) if opts.write else None

    c = scan(ROOT)
    if opts.command == "work":
        result = work.update(c, opts)
        failed = result.get("conflict") or any(i["level"] == "error" for i in c.issues)
        return result, c.issues, c.coverage, int(bool(failed)), work.render(result)
    audit.audit(c, opts.base or "HEAD")
    tables.check(c)
    relations.check(c)
    work.check(c)
    usage.check(c)
    reviews.check(c)
    home = view_check.check(c) if opts.command != "sync" else None
    counts = {k: len(getattr(c, k)) for k in ("topics", "decisions", "datasets", "experiments", "runs")}
    if opts.command == "sync":
        result = sync.synchronize(c, opts.write, before)
    elif opts.command == "doctor":
        result = dict(counts=counts, home=home, base_commit=c.base_commit, drift=c.drift,
                      changes=c.changes, reviews=c.reviews, work=c.work, decision_groups=c.decision_groups,
                      usage=c.usage, states=c.states, decision_scopes=c.decision_scopes)
        from . import sync
        if opts.release or c.resolve(sync.VERSION).exists() or c.resolve(sync.JOURNAL).exists():
            result["views"] = sync.synchronize(c, False, None)
        if opts.release:
            audit.release(c, bool(opts.base))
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
    levels = {i["level"] for i in c.issues}
    release = opts.command == "doctor" and opts.release
    if not code and ((release and levels & {"release", "view"}) or (opts.command == "sync" and "view" in levels)):
        code = 3
    text = ""
    if opts.format == "markdown":
        if opts.command == "sync":
            label = "已同步" if result["written"] else "同步受阻" if code in (1, 4) else "待同步" if code else "已一致"
            text = label + "　" + "、".join(result["changed_paths"])
        else:
            text = overview(result, c.coverage) if opts.command == "doctor" else render(result)
            if release:
                text += "\n- 交接文件　" + str(c.coverage["release"]["checked"]) + " 份。"
                text += "外部行情未验证，重建另需 SWING_RAW_DATA_ROOT 和 SWING_OUTPUT_DATA_DIR。"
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
        except ValueError as exc:
            code, message, action = 1, str(exc), "核对项目内路径和文件格式。"
        except (ImportError, OSError) as exc:
            code, message, action = 4, str(exc), "检查工作区读权限和 requirements-research.txt 依赖。"
        else:
            return emit(cmd, result, issues, coverage, code, text, as_json)
    level = {1: "error", 2: "usage", 4: "blocked"}[code]
    issue = dict(level=level, code=level.upper(),
                 subject=cmd, message=message, action=action, scope=[], path="")
    return emit(cmd, {}, [issue], {}, code, "", as_json)


def diagnostics(issues, result):
    """按用途合并相同版本提醒，逐次的路径和依据保留在 JSON。"""
    drift = {}
    grouped_codes = set()
    if "changes" in result and "target" not in result:
        from .reviews import grouped
        grouped_codes = {"DEPENDENCIES_CHANGED", "REFERENCE_DRIFT"}
        for group in grouped(result["changes"]):
            label = group["kind"] + " · " + group["path"]
            drift[group["role"], label, group["before_digest"], group["after_digest"]] = group["subjects"]
    for i in issues:
        if i["code"] == "VERSION_DRIFT":
            files = i["changed"]
            label = "依赖包版本" if isinstance(files, dict) else "、".join(files)
            if isinstance(files, dict) or not grouped_codes:
                drift.setdefault((i["role"], label, None, None), set()).add(i["subject"])
    if drift:
        print("\n## 历史版本差异（按用途复核）\n")
        for (role, label, _, _), keys in drift.items():
            names = sorted({key.split("/")[0] for key in keys})
            print(f"- {label}（{role}）涉及 {'、'.join(names)} 的 {len(keys)} 条记录。")
    for level, title in (("blocked", "执行受阻"), ("usage", "命令用法"), ("error", "证据或引用错误"),
                         ("release", "移交风险"), ("review", "需要复核"), ("view", "页面差异")):
        group = [i for i in issues if i["level"] == level and i["code"] not in grouped_codes | {"VERSION_DRIFT"}]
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
        diagnostics(issues, result)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
