"""受控目录和离线页面发布。最后替换版本记录，中断批次保留原件及写入指纹。"""

import fcntl
import os
import tempfile
from contextlib import contextmanager
from copy import copy
from pathlib import Path

from research.core import pack, sha

from . import view_check
from .formats import load_json, loads
from .render import END, OUTPUTS, README, START, VERSION, block, render
from .scan import Catalog

WORK = "research/.sync"
JOURNAL = WORK + "/pending.json"


def _read(c, name):
    path = c.resolve(name)
    return path.read_bytes() if path.exists() else None


def _hash(raw):
    return sha(raw) if raw is not None else None


def _controlled(path, raw):
    if path == README and raw is not None:
        text = raw.decode()
        if START in text or END in text:
            return sha(block(text).encode())
    return _hash(raw)


def fingerprints(c):
    """扫描前和持锁后分别读取原始字节，不能复用目录扫描时的摘要缓存。"""
    names = set(OUTPUTS) | {JOURNAL, "requirements.txt", "docs/entry-sop.md", "docs/backtest-parameters.md"}
    for name in ("research", "src", "tests", "scripts", "config", "output"):
        for folder, dirs, files in c.resolve(name).walk():
            dirs[:] = [d for d in dirs if name != "output" and not d.startswith((".", "__"))]
            for filename in files:
                if filename.startswith(".") or name == "output" and not filename.endswith(".csv"):
                    continue
                names.add((folder / filename).relative_to(c.root).as_posix())
    return {p: _hash(_read(c, p)) for p in sorted(names)}


@contextmanager
def _lock(c):
    directory = c.resolve(WORK)
    directory.mkdir(exist_ok=True)
    with c.resolve(WORK + "/lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield directory


def _guard(c, current, rendered):
    if c.resolve(JOURNAL).exists():
        pending = load_json(c.resolve(JOURNAL))
        for path, raw in current.items():
            actual = _controlled(path, raw)
            if actual not in (pending["before"][path], pending["after"][path]):
                raise ValueError(f"{path} 中断后又被手改，保留现场")
        return
    if current[VERSION] is None:
        approved = load_json(c.resolve("research/views/editorial.json"))["migration"]
        for path in OUTPUTS[:-1]:
            raw = current[path]
            if raw is not None and raw != rendered[path] and _hash(raw) not in approved[path]:
                raise ValueError(f"{path} 首迁发现未提取的手写内容，请先核对差异")
        return
    last = loads(current[VERSION])
    if last.get("schema_version") != 1 or set(last["outputs"]) != set(OUTPUTS[:-1]):
        raise ValueError(f"{VERSION} 上次生成记录不完整")
    for path, expected in last["outputs"].items():
        raw = current[path]
        if raw is not None and _controlled(path, raw) != expected:
            raise ValueError(f"{path} 派生内容与上次记录不同，拒绝覆盖。期望 {expected}，实际 {_controlled(path, raw)}")


def _previous(c, info, current):
    """中断后逐个辨认旧文件与本批已写的文件，恢复时保留 README 手写区。"""
    previous = dict(current)
    if not set(info["changed"]) <= set(OUTPUTS):
        raise ValueError("恢复清单越界")
    for name in info["changed"]:
        data = current[name]
        if _controlled(name, data) == info["before"][name]:
            continue
        if _controlled(name, data) != info["after"][name]:
            raise ValueError(f"{name} 已有手改，不能回退")
        old = _read(c, f"{WORK}/{info['directory']}/before/{name}")
        if _hash(old) != info["backup"][name]:
            raise ValueError(f"{name} 缺少正确的恢复副本")
        if name == README:
            text = data.decode()
            prior = old.decode()
            if START in prior:
                old = text.replace(block(text), block(prior)).encode()
            else:
                prefix, suffix = text.split(block(text))
                old = (prefix + suffix.removeprefix("\n\n")).encode()
        previous[name] = old
    return previous


def _retire(c, record):
    """只回收刚被替代的恢复记录明确列出的字节。未知文件和孤立批次原地保留。"""
    try:
        ident = record["directory"]
        if not ident.startswith("batch-") or Path(ident).name != ident:
            raise ValueError("恢复目录无效")
        folder = c.resolve(f"{WORK}/{ident}")
        allowed = {}
        dirs = set()
        for path in record["changed"]:
            if path not in OUTPUTS:
                raise ValueError("恢复路径越界")
            for role, key in (("before", "backup"), ("after", "staged")):
                file = folder / role / path
                allowed[file] = record.get(key, {}).get(path)
                dirs.update(parent for parent in file.parents if parent.is_relative_to(folder))
        contents = list(folder.rglob("*"))
        for item in contents:
            if item.is_symlink() or (item.is_dir() and item not in dirs):
                raise ValueError(f"未知目录或链接 {item.name}")
            if not item.is_dir() and (not item.is_file() or allowed.get(item) != sha(item.read_bytes())):
                raise ValueError(f"未知或已手改的文件 {item.name}")
        for item in sorted(contents, key=lambda p: -len(p.parts)):
            if item in dirs:
                item.rmdir()
            else:
                item.unlink()
        folder.rmdir()
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        c.issue("SYNC_BACKUP", "sync", WORK, f"保留未能安全回收的旧备份 · {exc}",
                "核对旧批次的恢复记录及手写内容。", level="review")


def _publish(c, original, files, changed, expected):
    with _lock(c) as work:
        if expected != fingerprints(c):
            raise ValueError("渲染期间输入或目标已变动，请重新读取后同步")
        journal = c.resolve(JOURNAL)
        # 重建中断的批次时，回退点仍指向上一次完整发布。
        pending = load_json(journal) if journal.exists() else None
        previous = _previous(c, pending, original) if pending else original
        last = c.resolve(WORK + "/previous.json")
        retired = [load_json(last)] if last.exists() else []
        if pending:
            retired.append(pending)
        staging = Path(tempfile.mkdtemp(dir=work, prefix="batch-"))
        touched = [p for p in OUTPUTS if previous[p] != files[p] or p in changed]
        record = dict(directory=staging.name, changed=touched,
                      before={k: _controlled(k, v) for k, v in previous.items()},
                      after={k: _controlled(k, v) for k, v in files.items()},
                      backup={k: _hash(v) for k, v in previous.items()},
                      staged={k: _hash(v) for k, v in files.items()})
        for name in touched:
            for role, data in (("before", previous[name]), ("after", files[name])):
                if data is None:
                    continue
                tmp = staging / role / name
                tmp.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_bytes(data)
                if tmp.read_bytes() != data:
                    raise OSError(f"{name} 暂存校验失败")
        log = staging / "journal.json"
        log.write_bytes(pack(record))
        if expected != fingerprints(c):
            raise ValueError("渲染期间输入或目标已变动，请重新读取后同步")
        os.replace(log, journal)
        for name in changed:  # VERSION 在白名单最后
            dst = c.resolve(name)
            if _read(c, name) != original[name]:
                raise ValueError(f"{name} 发布期间被修改")
            dst.parent.mkdir(exist_ok=True)
            os.replace(staging / "after" / name, dst)
        published = dict(expected)
        published.update({name: sha(files[name]) for name in OUTPUTS})
        published[JOURNAL] = sha(pack(record))
        if fingerprints(c) != published:
            raise ValueError("发布期间输入或目标已变动，请核对本批文件后重新同步")
        os.replace(journal, last)
        for old in retired:
            _retire(c, old)


def restore(root):
    """只回退可证明仍是上批写出的视图。调用位置为要恢复的仓库根目录。"""
    c = Catalog(root)
    with _lock(c) as work:
        journal = c.resolve(JOURNAL)
        log = journal if journal.exists() else c.resolve(WORK + "/previous.json")
        info = load_json(log)
        current = {name: _read(c, name) for name in OUTPUTS}
        previous = _previous(c, info, current)
        changes = {p: (current[p], previous[p]) for p in OUTPUTS if current[p] != previous[p]}
        if log != journal:
            os.replace(log, journal)
        for name, (actual, old) in changes.items():
            if actual != _read(c, name):
                raise ValueError(f"{name} 恢复期间被修改")
            if old is None:
                c.resolve(name).unlink()
            else:
                with tempfile.NamedTemporaryFile(dir=work, delete=False) as stream:
                    stream.write(old)
                os.replace(stream.name, c.resolve(name))
        journal.unlink()
        _retire(c, info)
        return list(changes)


def synchronize(c, write, expected):
    result = dict(changed_paths=[], input_digest=None, written=False)
    if any(i["level"] in ("blocked", "error") for i in c.issues):
        return result
    try:
        current = {name: _read(c, name) for name in OUTPUTS}
        if current[README] is None:
            raise ValueError(f"{README} 原手写区缺失，先从可信版本取回")
        interrupted = c.resolve(JOURNAL).exists()
        if interrupted and not write:
            c.issue("SYNC_INTERRUPTED", "sync", JOURNAL, "上次发布中断，派生文件可能来自不同批次",
                    "核对手改后用 sync --write 重建，或按规范恢复上版", level="view")
        files = render(c)
        preview = copy(c)
        preview.issues = []
        preview.coverage = {}
        view_check.check(preview, files)
        if preview.issues:
            first = preview.issues[0]
            raise ValueError(f"生成校验未通过 · {first['subject']} · {first['message']}")
        changed = [name for name in OUTPUTS if current[name] != files[name]]
        result.update(changed_paths=changed, input_digest=loads(files[VERSION])["input_digest"])
        _guard(c, current, files)
        if write and (changed or interrupted):
            _publish(c, current, files, changed, expected)
            result["written"] = True
            # 原先缺页的链接在本批重建后重新生效。
            c.issues = [i for i in c.issues if not (i["code"] == "LINK_TARGET" and i["level"] == "view")]
        elif write and expected != fingerprints(c):
            raise ValueError("渲染期间输入或目标已变动，请重新读取后同步")
        elif not write:
            for path in changed:
                c.issue("VIEW_STALE", path, path, "派生内容需要同步", "执行 sync --write", level="view")
    except (KeyError, ValueError, TypeError, IndexError) as exc:
        c.issue("SYNC_CONFLICT", "sync", "", str(exc), "核对原件和上次版本后重新同步",
                level="error" if write else "view")
    return result
