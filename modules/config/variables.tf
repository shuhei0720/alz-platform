variable "config_dir" {
  description = "config ディレクトリのパス。platform.yaml を読む。"
  type        = string
}

variable "profiles_dir" {
  description = "プロファイルを置いたディレクトリのパス。null のときは <config_dir>/profiles。"
  type        = string
  default     = null
}

variable "schemas_dir" {
  description = "schemas ディレクトリのパス。null のときは、このモジュールから見た ../../schemas。モジュールを相対パスで参照していることが前提。"
  type        = string
  default     = null
}
