# ポータルの情報

ポータルの画面に出ている情報は、ポータルのツールで読める。読めるのは、質問した人がポータルの画面で見られるものだけ（利用者は、権限を持つサブスクリプションと、自分の申請。基盤管理者は、すべて）。読めないと返されたものは、推測で埋めず、見る権限がないと答える。

- 基盤の構成と決まり: platform_overview
- 文書（利用者ガイド、設計書、決定の記録）: search_docs、read_doc
- 申請と問い合わせ、その進み具合: my_requests、request_detail
- 見られるサブスクリプションと、その要約（権限、費用、スコア、件数）: my_subscriptions
- サブスクリプションのセキュリティ、準拠、推奨事項: subscription_posture
- サブスクリプションの費用の内訳: subscription_costs
- 払い出しの定義（予算、権限、ネットワーク、適用除外、Defender for Cloud のプラン）: landing_zone_definition
- 台帳（サブスクリプション、Private DNS ゾーン、ポリシーの適用除外、権限）: ledger。view に subscriptions、dns、exemptions、access のどれかを入れる。Private DNS ゾーンの名前が空いているか、適用除外の期限がいつか、だれがどのロールを持つか（IaC の外で付けたものがないか）は、ここで確かめる
- お知らせ: notices
- IP アドレスのプールと割り当て: ip_addresses
- 基盤の費用と、その配賦: cost_allocation

サブスクリプションは、subscription に、表示名、払い出しの名前か ID を入れる。空にすると、相談の画面で選んだサブスクリプション。
