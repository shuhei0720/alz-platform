// サブスクリプション 1 つの画面。上に要約の札、その下に、費用、セキュリティ、準拠、推奨事項。
import { ArrowUpRight, PenLine } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router";
import { type Insight, type Session, useInsights, useSubscription } from "../api";
import { LevelBadge } from "../components/Badge";
import { Callout } from "../components/Callout";
import { BudgetMeter, Meter, Tile } from "../components/Charts";
import { Empty, ErrorState, Loading } from "../components/States";
import { money, percent } from "../format";
import { closedReason } from "./Requests";
import { SubscriptionCosts } from "./SubscriptionCosts";
import { Advisor, Compliance, Security } from "./SubscriptionFindings";

const TABS = [
  { key: "costs", label: "費用" },
  { key: "security", label: "セキュリティ" },
  { key: "compliance", label: "準拠" },
  { key: "advisor", label: "推奨事項" },
] as const;

export function SubscriptionPage({ session }: { session: Session }) {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const subscription = useSubscription(id);

  if (subscription.isPending) return <Loading label="サブスクリプションを読み込んでいます" />;
  if (subscription.isError) {
    return <ErrorState error={subscription.error} onRetry={() => subscription.refetch()} />;
  }
  const found = subscription.data;
  if (!found) {
    return (
      <Empty title="サブスクリプションが見つかりません">
        <p>ID が違うか、このサブスクリプションの Azure のロールを持っていません。</p>
        <p>
          <Link className="button" to="/">
            ホームへ戻る
          </Link>
        </p>
      </Empty>
    );
  }

  const tab = TABS.find((item) => item.key === params.get("tab"))?.key ?? "costs";
  // 申請できるのは、払い出したもので、所有者か共同作成者のロールを持っているとき。
  const requestable =
    closedReason(session.platform) === "" && found.landing_zone !== "" && found.can_request;
  return (
    <>
      <p className="crumbs">
        <Link to="/">ホーム</Link> › {found.display_name}
      </p>
      <header className="entry">
        <h1 className="entry__title">{found.display_name}</h1>
        <div className="entry__body">
          <dl className="kv">
            <dt>管理グループ</dt>
            <dd>{found.management_group || "なし"}</dd>
            <dt>Azure での名前</dt>
            <dd>{found.name}</dd>
            <dt>ID</dt>
            <dd className="mono">{found.id}</dd>
            <dt>あなたの権限</dt>
            <dd>
              <LevelBadge level={found.level} />
            </dd>
          </dl>
        </div>
        <p className="entry__foot">
          {requestable && (
            <Link to={`/requests/new?landing_zone=${found.landing_zone}`}>
              <PenLine size={13} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> 申請する
            </Link>
          )}
          <a
            href={`https://portal.azure.com/#@/resource/subscriptions/${found.id}/overview`}
            target="_blank"
            rel="noreferrer"
          >
            Azure ポータルで開く
            <ArrowUpRight size={13} aria-hidden="true" style={{ verticalAlign: "-2px" }} />
          </a>
        </p>
      </header>

      {session.platform.deployed ? (
        <>
          <Summary id={found.id} />
          <nav className="tabs" aria-label="表示する内容">
            {TABS.map((item) => (
              <Link
                key={item.key}
                to={`?tab=${item.key}`}
                replace
                aria-current={item.key === tab ? "page" : undefined}
              >
                {item.label}
              </Link>
            ))}
          </nav>
          {tab === "costs" && <SubscriptionCosts subscription={found} />}
          {tab === "security" && <Security subscription={found} requestable={requestable} />}
          {tab === "compliance" && <Compliance subscription={found} requestable={requestable} />}
          {tab === "advisor" && <Advisor subscription={found} />}
        </>
      ) : (
        <Callout tone="warn" title="基盤がデプロイされていません">
          <p>費用、セキュリティ、準拠の表示は、基盤がある間だけ使えます。</p>
        </Callout>
      )}
    </>
  );
}

/** 要約の札。押すと、その内容のタブに替わる。 */
function Summary({ id }: { id: string }) {
  const insights = useInsights();
  if (insights.isPending) return <Loading label="要約を読み込んでいます" rows={1} />;
  if (insights.isError) {
    return <ErrorState error={insights.error} onRetry={() => insights.refetch()} />;
  }
  const insight = insights.data[id];
  if (!insight) return null;
  return (
    <ul className="tiles" aria-label="要約">
      <li>
        <CostTile cost={insight.cost} />
      </li>
      <li>
        <Tile
          label="セキュアスコア"
          value={insight.score === null ? "—" : `${insight.score}%`}
          to="?tab=security"
        >
          {insight.score !== null && (
            <Meter value={insight.score / 100} label={`100 点満点の ${insight.score} 点`} />
          )}
          {insight.score === null
            ? "まだ採点されていません"
            : insight.high > 0
              ? `重大度「高」の推奨事項 ${insight.high} 件`
              : "重大度「高」の推奨事項はありません"}
        </Tile>
      </li>
      <li>
        <Tile label="ポリシーの非準拠" value={`${insight.noncompliant} 件`} to="?tab=compliance">
          決まりに合っていない項目
        </Tile>
      </li>
      <li>
        <Tile label="推奨事項" value={`${insight.advisor} 件`} to="?tab=advisor">
          Azure Advisor からの提案
        </Tile>
      </li>
    </ul>
  );
}

function CostTile({ cost }: { cost: Insight["cost"] }) {
  if (cost.state !== "ready") {
    return (
      <Tile label="今月の費用" value={cost.state === "pending" ? "集計中" : "—"} to="?tab=costs">
        {cost.state === "pending" ? "Azure から読んでいます" : "読めませんでした"}
      </Tile>
    );
  }
  const { currency, total, forecast, budget } = cost;
  return (
    <Tile label="今月の費用" value={money(total, currency)} to="?tab=costs">
      {budget !== null && <BudgetMeter amount={forecast} budget={budget} />}
      月末の見込み {money(forecast, currency)}
      {budget !== null && `（予算の ${percent(forecast / budget)}）`}
    </Tile>
  );
}
