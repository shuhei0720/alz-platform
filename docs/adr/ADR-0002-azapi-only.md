---
id: ADR-0002
title: Terraform のプロバイダーは azapi だけを使う
status: approved
audience: platform
updated: 2026-12-17
---

# ADR-0002: Terraform のプロバイダーは azapi だけを使う

## 状況

Azure のリソースを Terraform で作る方法には、`azurerm`、`azapi`、Azure Verified Modules（AVM）がある。
複数を混ぜると、同じ種類のリソースでも書き方、再試行の挙動、対応している API のバージョンが揃わない。

## 決定

- リソースの作成と読み取りは `azapi` だけで行う。
- 例外は `alz` プロバイダー。ALZ のポリシーライブラリを読むデータソースとしてだけ使う。リソースは作らせない。
- AVM などの外部モジュールは使わない。

## 理由

- Azure Resource Manager の API をそのまま書くので、新しい機能（AVNM の IPAM など）をプロバイダーの対応を待たずに使える。
- 再試行の条件をリソースごとに指定できる。1 回の apply で完了させやすい。
- ALZ のライブラリは、定義の継承と上書きを解決する処理が要る。自作すると ALZ の更新に追従できなくなるので、`alz` に任せる。

## 受け入れること

- API のバージョンと本文の形を自分で管理する。バージョンは定期的に見直す。
- `azapi` で作れないもの（Entra ID のアプリ登録など、Microsoft Graph のリソース）は Terraform の外で扱う。
