"""azapi の再試行の設定が、手で消されたものの読み取りを待ち続けないことの確認。

azapi は、retry.error_message_regex を、作成・更新・読み取り・削除のすべての要求に使う。
ないものを読んだときに返るエラーコードを、そのまま再試行の対象にすると、手で消されたリソースを、
plan が時間切れ（5 分）まで待って失敗し、作り直せない（2026-12-22 に実環境で確かめた。手で消した
ログの書き出し先のリソースグループで、ストレージアカウントの読み取りが ResourceGroupNotFound を
待ち続けた）。そのコードは、書き込みのときだけ待つ前置き（module.config.retry.on_write）を付ける。
"""

from __future__ import annotations

import re

import pytest

from alzkit.paths import RepoPaths

# ないものを読んだ（GET）ときに、Azure が返すコード（2026-12-22 に実環境で確かめた）。
# Private DNS ゾーンの ResourceNotFound は入れない。ゾーンの作成の完了を待つ途中の読み取りで返り、
# 待たないと、ゾーンはあるのに state に入らない（stacks/connectivity/dns.tf）。
RETURNED_BY_READS = (
    "ResourceGroupNotFound",
    "PolicyDefinitionNotFound",
    "PolicySetDefinitionNotFound",
)

# azapi が正規表現を当てる、エラーの文面（Azure SDK for Go の ResponseError）。
ERROR = """{method} https://management.azure.com/subscriptions/0000/resourceGroups/rg-x/providers/Microsoft.Storage/storageAccounts/stx
--------------------------------------------------------------------------------
RESPONSE 404: 404 Not Found
ERROR CODE: ResourceGroupNotFound
--------------------------------------------------------------------------------
{{
  "error": {{
    "code": "ResourceGroupNotFound",
    "message": "Resource group 'rg-x' could not be found."
  }}
}}
--------------------------------------------------------------------------------
"""


def _on_write(repo: RepoPaths) -> str:
    text = (repo.root / "modules" / "config" / "outputs.tf").read_text(encoding="utf-8")
    found = re.search(r'^\s*retry_on_write\s*=\s*"([^"]+)"$', text, re.MULTILINE)
    assert found is not None, "modules/config/outputs.tf に retry_on_write がない"
    return found.group(1)


@pytest.mark.parametrize(
    ("method", "retried"),
    [("PUT", True), ("POST", True), ("PATCH", True), ("GET", False), ("DELETE", False)],
)
def test_not_found_is_retried_only_on_writes(repo: RepoPaths, method: str, retried: bool) -> None:
    pattern = re.compile(_on_write(repo) + "ResourceGroupNotFound")

    assert bool(pattern.search(ERROR.format(method=method))) is retried


def test_codes_returned_by_reads_are_always_behind_the_write_prefix(repo: RepoPaths) -> None:
    literal = re.compile(r'"([^"]*?)(' + "|".join(RETURNED_BY_READS) + r')"')
    bare: list[str] = []
    prefixed = 0
    for directory in (repo.root / "stacks", repo.root / "modules"):
        for path in sorted(directory.rglob("*.tf")):
            if ".terraform" in path.parts:
                continue
            lines = path.read_text(encoding="utf-8").splitlines()
            for number, line in enumerate(lines, start=1):
                if line.lstrip().startswith("#"):
                    continue
                for found in literal.finditer(line):
                    if found.group(1).endswith(("retry_on_write}", "retry.on_write}")):
                        prefixed += 1
                    else:
                        bare.append(f"{repo.relative(path)}:{number}: {found.group(2)}")

    assert bare == []
    # 探し方が合っていることの確認（共通の定義と、ポリシーの定義の 2 つ、接続の 1 つ）。
    assert prefixed >= len(RETURNED_BY_READS)
