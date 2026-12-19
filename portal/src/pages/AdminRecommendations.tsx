// 基盤管理者の、基盤全体の推奨事項（FR-SEC-08）。すべてのサブスクリプションで出ている
// Defender for Cloud の推奨事項を、推奨事項ごとにまとめて出す。承知のうえで受け入れるものは、
// 基盤全体で除外する（申請。承認すると、基盤のパイプラインが適用する）。

import { ShieldOff } from "lucide-react";
import { Link } from "react-router";
import {
  type PlatformExemption,
  type PlatformRecommendation,
  type Session,
  usePlatformSecurity,
} from "../api";
import { Badge } from "../components/Badge";
import { Empty, ErrorState, Loading } from "../components/States";
import { Finding, LevelBadge, Lines } from "./SubscriptionFindings";

const ORIGINS: Record<
  PlatformExemption["origin"],
  { label: string; tone: "info" | "neutral" | "ok" }
> = {
  added: { label: "管理者の申請", tone: "info" },
  design: { label: "基盤の設計", tone: "neutral" },
  auto: { label: "ALZ と重なる", tone: "ok" },
};

const CATEGORIES: Record<PlatformExemption["category"], string> = {
  waiver: "承知のうえで受け入れる",
  mitigated: "別の方法で満たしている",
};

export function AdminRecommendations({ session }: { session: Session }) {
  const admin = session.user.admin;
  const deployed = session.platform.deployed;
  const found = usePlatformSecurity(admin && deployed);

  if (!admin) {
    return (
      <Empty title="基盤管理者だけが使えます">
        <p>この画面は、基盤管理者のためのものです。</p>
      </Empty>
    );
  }
  return (
    <>
      <header className="entry">
        <p className="entry__stamp">
          <Link to="/admin">管理</Link> › 推奨事項
        </p>
        <h1 className="entry__title">推奨事項（基盤全体）</h1>
        <div className="entry__body">
          <p>
            すべてのサブスクリプションで出ている、Defender for Cloud
            の推奨事項です。承知のうえで受け入れるものは、基盤全体で除外できます。除外は申請になり、承認すると、基盤のパイプラインが
            Azure
            に適用します。払い出しごとに除外するものは、利用者が「ポリシーの適用除外」で申請します。
          </p>
        </div>
      </header>
      {!deployed ? (
        <Empty title="基盤がデプロイされていません">
          <p>基盤をデプロイすると、推奨事項が出ます。</p>
        </Empty>
      ) : found.isPending ? (
        <Loading label="推奨事項を読み込んでいます" rows={4} />
      ) : found.isError ? (
        <ErrorState error={found.error} onRetry={() => found.refetch()} />
      ) : (
        <>
          <Recommendations items={found.data.recommendations} />
          <Exemptions items={found.data.exemptions} />
        </>
      )}
    </>
  );
}

function Recommendations({ items }: { items: PlatformRecommendation[] }) {
  return (
    <section className="entry" aria-labelledby="platform-recommendations-title">
      <h2 className="entry__title" id="platform-recommendations-title">
        満たしていない推奨事項（{items.length} 件）
      </h2>
      <p className="entry__note">
        重大度の高い順です。同じ重大度では、当たっているサブスクリプションの多いものが先です。
      </p>
      <div className="entry__body">
        {items.length === 0 ? (
          <Empty title="満たしていない推奨事項はありません" />
        ) : (
          <ul className="findings">
            {items.map((item) => (
              <Finding
                key={item.key}
                badge={<LevelBadge what="重大度" level={item.severity} />}
                title={item.title}
                meta={`サブスクリプション ${item.subscriptions.length} 件・リソース ${item.resources} 件`}
              >
                <Lines lines={item.description} />
                <h3>当たっているサブスクリプション</h3>
                <ul className="resources">
                  {item.subscriptions.map((subscription) => (
                    <li key={subscription.id}>
                      <Link to={`/subscriptions/${subscription.id}?tab=security`}>
                        {subscription.name}
                      </Link>
                    </li>
                  ))}
                </ul>
                <p>
                  {item.mcsb ? (
                    <Link className="button" to={`/requests/new/benchmark?mcsb=${item.mcsb}`}>
                      <ShieldOff size={15} aria-hidden="true" />
                      基盤全体で除外する
                    </Link>
                  ) : (
                    "ポリシーから出たものではないので、ポータルの申請では除外できません。"
                  )}
                </p>
              </Finding>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

function Exemptions({ items }: { items: PlatformExemption[] }) {
  return (
    <section className="entry" aria-labelledby="platform-exemptions-title">
      <h2 className="entry__title" id="platform-exemptions-title">
        基盤全体の適用除外（{items.length} 件）
      </h2>
      <p className="entry__note">
        いま Azure に置いてあるものです。Microsoft Cloud Security Benchmark の v1 と v2 は、まとめて
        1 つにしています。
      </p>
      <div className="entry__body">
        {items.length === 0 ? (
          <Empty title="基盤全体の適用除外はありません" />
        ) : (
          <ul className="findings">
            {items.map((item) => (
              <Finding
                key={`${item.scope}/${item.name}`}
                badge={<Badge tone={ORIGINS[item.origin].tone}>{ORIGINS[item.origin].label}</Badge>}
                title={item.name}
                meta={`ポリシー ${item.policies.length} 件`}
              >
                <dl className="kv">
                  <dt>区分</dt>
                  <dd>{CATEGORIES[item.category] ?? item.category}</dd>
                  <dt>理由</dt>
                  <dd>{item.reason}</dd>
                  <dt>置いた場所</dt>
                  <dd>{item.scope === "root" ? "基盤全体（最上位の管理グループ）" : item.scope}</dd>
                  <dt>版</dt>
                  <dd>{item.versions.join("、")}</dd>
                </dl>
                <h3>除外しているポリシー</h3>
                <ul className="resources">
                  {item.policies.map((policy) => (
                    <li key={policy.id}>{policy.title}</li>
                  ))}
                </ul>
              </Finding>
            ))}
          </ul>
        )}
        <p className="steps__actions">
          <Link className="button" to="/requests/new/benchmark">
            基盤全体の適用除外を変える
          </Link>
        </p>
        <p className="entry__note">
          申請で変えられるのは、管理者の申請で足したものだけです。ALZ
          と重なるものは、自動で除外しています。基盤の設計で除外したもの（基盤の別の仕組みで満たしているもの、廃止された機能など）は、リポジトリの
          config/policy.yaml にあり、変えるときは PR にします。
        </p>
      </div>
    </section>
  );
}
