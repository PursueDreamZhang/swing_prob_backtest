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
def repo(tmp_path):
    root = tmp_path / "case"
    raw = subprocess.check_output(["git", "archive", "--format=tar", "d99205c"], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        tar.extractall(root, filter="data")
    for relative in ("research/library", "research/views", "research/manage.py",
                     "research/engines.py", "requirements-research.txt", ".gitignore"):
        src = ROOT / relative
        if src.is_dir():
            shutil.copytree(src, root / relative, dirs_exist_ok=True)
        elif src.is_file():
            shutil.copy2(src, root / relative)

    def git(*args):
        subprocess.run(["git", *args], cwd=root, capture_output=True, check=True)

    git("init", "-q")
    git("add", ".")
    git("-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
        "commit", "-qm", "fixture")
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
