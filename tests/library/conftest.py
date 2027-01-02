import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def repo(tmp_path, request):
    root = tmp_path / "case"
    base = getattr(request, "param", "d99205c")
    def git(*args):
        subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=root,
                       capture_output=True, check=True)

    sources = ["research/library", "research/views", "research/manage.py",
               "research/engines.py", "requirements-research.txt", "tests/library", ".gitignore"]
    if base == "9671a3f":
        # A91 保留真实的已接受提交作父版本。仅测试临时目录有独立的候选快照。
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", "--no-checkout", ROOT, root], check=True)
        git("checkout", "--detach", "-q", base)
        sources.extend(["AGENTS.md", "README.md", "research/GUIDE.md"])
    else:
        raw = subprocess.check_output(["git", "archive", "--format=tar", base], cwd=ROOT)
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            tar.extractall(root, filter="data")
    for relative in sources:
        src = ROOT / relative
        if src.is_dir():
            shutil.copytree(src, root / relative, dirs_exist_ok=True)
        elif src.is_file():
            shutil.copy2(src, root / relative)

    if base != "9671a3f":
        git("init", "-q")
        git("add", ".")
        git("-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
    return root


@pytest.fixture
def cli(repo):
    def call(*args, code=0):
        cmd = [sys.executable, "-B", "-m", "research.library", *args, "--format", "json"]
        p = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=60)
        assert p.returncode == code, (p.returncode, p.stdout, p.stderr)
        doc = json.loads(p.stdout)
        assert doc["exit_code"] == code
        return doc
    return call
