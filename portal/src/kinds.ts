// 文書の種類。読む人の多い順に並べる。
import type { DocumentKind } from "./api";

export const KINDS: { kind: DocumentKind; label: string; note: string }[] = [
  { kind: "guide", label: "利用者ガイド", note: "申請の手順、ネットワークとポリシーの決まり" },
  { kind: "operations", label: "運用手順", note: "初期設定、デプロイと削除、日々の運用" },
  { kind: "design", label: "設計", note: "基盤とポータルの設計" },
  { kind: "requirements", label: "要件", note: "この基盤が満たすこと" },
  { kind: "decision", label: "設計判断の記録", note: "なぜそう決めたか" },
];
