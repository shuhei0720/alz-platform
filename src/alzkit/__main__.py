"""コマンドライン。

uv run alzkit validate [--strict]   設定を検証する
uv run alzkit docs check            文書を検証する
uv run alzkit docs generate         文書の自動生成ブロックを更新する
uv run alzkit terraform check       Terraform の静的検査（書式、構文、テスト、tflint）
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from alzkit import docs, terraform
from alzkit.paths import RepoPaths, find_repo_root
from alzkit.problems import Problem, has_errors
from alzkit.validate import validate_config


def _report(problems: list[Problem], ok_message: str) -> int:
    for problem in problems:
        print(problem, file=sys.stderr)
    if has_errors(problems):
        return 1
    print(ok_message)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="alzkit", description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, help="リポジトリのルート（既定は自動検出）")
    commands = parser.add_subparsers(dest="command", required=True)

    validate = commands.add_parser("validate", help="設定を検証する")
    validate.add_argument(
        "--strict", action="store_true", help="仮の値が残っていたら失敗にする（デプロイ前に使う）"
    )

    docs_parser = commands.add_parser("docs", help="文書を検証・更新する")
    docs_commands = docs_parser.add_subparsers(dest="docs_command", required=True)
    docs_commands.add_parser("check", help="文書を検証する")
    docs_commands.add_parser("generate", help="自動生成ブロックを更新する")

    terraform_parser = commands.add_parser("terraform", help="Terraform を検査する")
    terraform_commands = terraform_parser.add_subparsers(dest="terraform_command", required=True)
    terraform_commands.add_parser("check", help="書式、構文、テスト、tflint を実行する")

    args = parser.parse_args(argv)
    paths = RepoPaths(args.root.resolve() if args.root else find_repo_root())

    if args.command == "validate":
        return _report(validate_config(paths, strict=args.strict), "設定に問題はありません")

    if args.command == "terraform":
        return terraform.check(paths)

    if args.docs_command == "generate":
        changed, problems = docs.write_generated(paths)
        for path in changed:
            print(f"更新: {paths.relative(path)}")
        return _report(problems, "自動生成ブロックは最新です")

    return _report(docs.check_documents(paths), "文書に問題はありません")


if __name__ == "__main__":
    sys.exit(main())
