"""コマンドライン。

uv run alzkit validate [--strict]   設定を検証する
uv run alzkit docs check            文書を検証する
uv run alzkit docs generate         文書の自動生成ブロックを更新する
uv run alzkit terraform check       Terraform の静的検査（書式、構文、テスト、tflint）
uv run alzkit seed plan             種まきで何が変わるかを表示する（読み取りだけ）
uv run alzkit seed apply            種まきを実行する
uv run alzkit ci env                パイプライン用: Azure へのサインインに使う環境変数
uv run alzkit ci client-id <ID 名>  パイプライン用: CI 用の ID のクライアント ID を Azure から読む
uv run alzkit ci backend <スタック> パイプライン用: state の置き場所（terraform init に渡す）
uv run alzkit ci state-exists <スタック>  パイプライン用: state がもう置かれているか
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from alzkit import ci, config, docs, seed, terraform
from alzkit.paths import RepoPaths, find_repo_root
from alzkit.problems import Problem, has_errors
from alzkit.validate import validate_config


def _ci(paths: RepoPaths, args: argparse.Namespace) -> int:
    platform = config.load(paths.config, paths.schemas)

    if args.ci_command == "backend":
        print(ci.backend_config(platform, args.stack), end="")
        return 0

    if args.ci_command == "env":
        try:
            client_id = args.client_id or ci.plan_client_id(paths.config)
        except ci.SeedMissing as error:
            print(error, file=sys.stderr)
            return 1
        for key, value in ci.environment(platform, client_id).items():
            print(f"{key}={value}")
        return 0

    from alzkit.arm import ArmClient
    from alzkit.credential import default_credential

    credential = default_credential(platform.tenant_id)
    if args.ci_command == "state-exists":
        print("true" if ci.state_exists(platform, credential, args.stack) else "false")
        return 0

    with ArmClient(credential) as arm:
        print(ci.lookup_client_id(platform, arm, args.identity))
    return 0


def _seed(paths: RepoPaths, *, apply: bool) -> int:
    from alzkit.arm import ArmWriter
    from alzkit.credential import default_credential

    problems = validate_config(paths, strict=True)
    if has_errors(problems):
        return _report(problems, "")
    platform = config.load(paths.config, paths.schemas)
    with ArmWriter(default_credential(platform.tenant_id)) as arm:
        result = seed.run(platform, arm, apply=apply)
    for change in result.changes:
        print(change)
    if not apply:
        print(
            f"\n変更が必要なもの: {len(result.pending)} 件（読み取りだけで、何も変更していません）"
        )
        return 0
    if seed.write_seed_file(paths.config, result):
        print(f"\n更新: config/{seed.SEED_FILE}（コミットしてください）")
    print(f"\n種まきが終わりました。変更したもの: {len(result.pending)} 件")
    return 0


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

    seed_parser = commands.add_parser("seed", help="パイプラインの土台を人の権限で作る")
    seed_commands = seed_parser.add_subparsers(dest="seed_command", required=True)
    seed_commands.add_parser("plan", help="何が変わるかを表示する（読み取りだけ）")
    seed_commands.add_parser("apply", help="実行する")

    ci_parser = commands.add_parser("ci", help="パイプラインが使う道具")
    ci_commands = ci_parser.add_subparsers(dest="ci_command", required=True)
    ci_env = ci_commands.add_parser("env", help="サインインに使う環境変数を KEY=VALUE で出す")
    ci_env.add_argument("--client-id", help="使う ID のクライアント ID（既定は plan 用の ID）")
    ci_client = ci_commands.add_parser("client-id", help="CI 用の ID のクライアント ID を読む")
    ci_client.add_argument("identity", help="ID の名前（GitHub の環境名と同じ）")
    ci_backend = ci_commands.add_parser("backend", help="state の置き場所を出す")
    ci_backend.add_argument("stack", help="スタックの名前")
    ci_state = ci_commands.add_parser("state-exists", help="state があれば true、なければ false")
    ci_state.add_argument("stack", help="スタックの名前")

    args = parser.parse_args(argv)
    paths = RepoPaths(args.root.resolve() if args.root else find_repo_root())

    if args.command == "validate":
        return _report(validate_config(paths, strict=args.strict), "設定に問題はありません")

    if args.command == "terraform":
        return terraform.check(paths)

    if args.command == "seed":
        return _seed(paths, apply=args.seed_command == "apply")

    if args.command == "ci":
        return _ci(paths, args)

    if args.docs_command == "generate":
        changed, problems = docs.write_generated(paths)
        for path in changed:
            print(f"更新: {paths.relative(path)}")
        return _report(problems, "自動生成ブロックは最新です")

    return _report(docs.check_documents(paths), "文書に問題はありません")


if __name__ == "__main__":
    sys.exit(main())
