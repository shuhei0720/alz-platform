# ポリシーを、本番の管理グループ階層に適用する。
#
# 中身は modules/policy にある。検証用の階層（stacks/policy-canary）と同じものを適用する。
# パイプラインは、検証用の階層への適用が成功してから、このスタックを適用する。

module "config" {
  source     = "../../modules/config"
  config_dir = "${path.root}/../../config"
}

module "policy" {
  source     = "../../modules/policy"
  hierarchy  = "root"
  config_dir = "${path.root}/../../config"
}
