# Terraform の lint。モジュールとスタックのすべてに同じ規則を当てる。
# 実行: uv run alzkit terraform check（tflint があれば一緒に実行する）

config {
  # 相対パスで参照しているモジュール（modules/config など）の中も検査する。
  call_module_type = "local"
}

# terraform プラグインは tflint に同梱されている。
# 既定の recommended に加えて、命名規則、説明の必須、標準のファイル構成も検査する。
plugin "terraform" {
  enabled = true
  preset  = "all"
}
