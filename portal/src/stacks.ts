// スタックの名前（config/stacks.yaml）の、画面での呼び方。ここにない名前は、そのまま出す。
export const STACKS: Record<string, string> = {
  bootstrap: "常設部分",
  "management-groups-canary": "検証用の階層（管理グループ）",
  "policy-canary": "検証用の階層（ポリシー）",
  "management-groups": "管理グループ",
  management: "ログ基盤と通知",
  connectivity: "ネットワーク",
  policy: "ポリシー",
  "landing-zones": "払い出し",
  verify: "残っているものがないことの確認",
};
