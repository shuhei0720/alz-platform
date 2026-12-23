"""初期設定アプリの起動。配布物を GitHub のリリースから読んで展開し、アプリを起動する。

Container App の中で、Python の標準ライブラリだけで動く（アプリと依存ライブラリは、配布物の中）。
"""

import os
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path("/tmp/setup")

ROOT.mkdir(parents=True, exist_ok=True)
archive = ROOT / "release.tar.gz"
with urllib.request.urlopen(os.environ["ALZSETUP_PACKAGE_URL"], timeout=120) as reply:
    archive.write_bytes(reply.read())
with tarfile.open(archive) as release:
    release.extractall(ROOT, filter="data")
archive.unlink()

os.environ.update(PYTHONPATH=str(ROOT / "app"), ALZPORTAL_REPO=str(ROOT / "repo"))
os.execv(sys.executable, [sys.executable, "-m", "alzsetup"])
