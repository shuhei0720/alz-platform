// スタックの名前（config/stacks.yaml）の、画面での呼び方。ここにない名前は、そのまま出す。
import { defineText, textOf } from "./i18n";

export const STACK_NAMES = defineText(
  {
    bootstrap: "常設部分",
    "management-groups-canary": "検証用の階層（管理グループ）",
    "policy-canary": "検証用の階層（ポリシー）",
    "management-groups": "管理グループ",
    "log-archive": "ログの書き出し先",
    management: "ログ基盤と通知",
    connectivity: "ネットワーク",
    policy: "ポリシー",
    entra: "チームとアプリの登録",
    "landing-zones": "払い出し",
    purchases: "予約の購入",
    portal: "ポータル",
    verify: "残っているものがないことの確認",
  },
  {
    bootstrap: "Always-on part",
    "management-groups-canary": "Canary hierarchy (management groups)",
    "policy-canary": "Canary hierarchy (policy)",
    "management-groups": "Management groups",
    "log-archive": "Log archive",
    management: "Logs and notifications",
    connectivity: "Network",
    policy: "Policy",
    entra: "Teams and app registrations",
    "landing-zones": "Vending",
    purchases: "Reservation purchases",
    portal: "Portal",
    verify: "Check that nothing is left",
  },
);

/** 呼び方のあるスタックか。 */
export function isKnownStack(name: string): boolean {
  return Object.hasOwn(STACK_NAMES.ja, name);
}

/** スタックの、いまの言語での呼び方。ここにない名前は、そのまま返す。 */
export function stackLabel(name: string): string {
  const names: Record<string, string> = textOf(STACK_NAMES);
  return isKnownStack(name) ? (names[name] ?? name) : name;
}

/**
 * これまでの形（名前 → 呼び方）。読むたびに、いまの言語の呼び方を返す。
 * 新しく書くところでは、`stackLabel` か `useText(STACK_NAMES)` を使う。
 */
export const STACKS: Record<string, string> = new Proxy(STACK_NAMES.ja as Record<string, string>, {
  get: (target, name) =>
    typeof name === "string" && Object.hasOwn(target, name)
      ? (textOf(STACK_NAMES) as Record<string, string>)[name]
      : undefined,
});
