import { ArrowUpRight, BookOpen, Building2, Layers } from "lucide-react";
import { Link } from "react-router";
import { type Session, type Subscription, useDocuments, useSubscriptions } from "../api";
import { Badge, LevelBadge } from "../components/Badge";
import { Callout } from "../components/Callout";
import { Empty, ErrorState, Loading } from "../components/States";

export function Home({ session }: { session: Session }) {
  const { user, platform } = session;
  return (
    <div className="page">
      <header className="page__head">
        <div>
          <h1 className="page__title">{user.name} さん、こんにちは</h1>
          <p className="page__lead">
            {platform.name} の利用者向けの窓口です。自分のサブスクリプションの状態を確かめ、
            基盤の決まりと使い方を調べられます。
          </p>
        </div>
      </header>

      {!platform.deployed && <NotDeployed admin={user.admin} />}

      <section className="section" aria-labelledby="subscriptions-title">
        <div className="section__head">
          <h2 className="section__title" id="subscriptions-title">
            {user.admin ? "すべてのサブスクリプション" : "あなたのサブスクリプション"}
          </h2>
          <p className="section__note">
            {user.admin
              ? "最上位の管理グループの下にあるものを表示しています"
              : "Azure のロールを持っているものを表示しています"}
          </p>
        </div>
        <Subscriptions admin={user.admin} />
      </section>

      <section className="section" aria-labelledby="docs-title">
        <div className="section__head">
          <h2 className="section__title" id="docs-title">
            文書
          </h2>
          <Link to="/docs">すべての文書を見る</Link>
        </div>
        <RecentDocuments />
      </section>
    </div>
  );
}

function NotDeployed({ admin }: { admin: boolean }) {
  return (
    <Callout tone="warn" title="基盤はデプロイされていません">
      {admin ? (
        <p>
          管理グループの階層、ポリシー、共有ネットワークがない状態です。申請と、費用・準拠の表示は止めています。
          文書は、このまま見られます。
        </p>
      ) : (
        <p>
          いまは申請を受け付けていません。基盤管理者が基盤をデプロイすると、使えるようになります。
          文書は、このまま見られます。
        </p>
      )}
    </Callout>
  );
}

function Subscriptions({ admin }: { admin: boolean }) {
  const subscriptions = useSubscriptions();
  if (subscriptions.isPending) return <Loading label="サブスクリプションを読み込んでいます" />;
  if (subscriptions.isError) {
    return <ErrorState error={subscriptions.error} onRetry={() => subscriptions.refetch()} />;
  }
  if (subscriptions.data.length === 0) {
    return (
      <Empty title="表示できるサブスクリプションがありません">
        <p>
          {admin
            ? "最上位の管理グループの下に、サブスクリプションがありません。"
            : "Azure のロールを持っているサブスクリプションがありません。払い出しを受けると、ここに表示されます。"}
        </p>
      </Empty>
    );
  }
  return (
    <ul className="grid" style={{ listStyle: "none", margin: 0, padding: 0 }}>
      {subscriptions.data.map((subscription) => (
        <li key={subscription.id}>
          <SubscriptionCard subscription={subscription} />
        </li>
      ))}
    </ul>
  );
}

const KINDS = {
  platform: { label: "基盤用", icon: Layers },
  "landing-zone": { label: "払い出し", icon: Building2 },
  other: { label: "定義なし", icon: Building2 },
} as const;

function SubscriptionCard({ subscription }: { subscription: Subscription }) {
  const kind = KINDS[subscription.kind];
  return (
    <article className="card" aria-label={subscription.display_name}>
      <div
        style={{ display: "flex", justifyContent: "space-between", gap: 10, alignItems: "start" }}
      >
        <div style={{ minWidth: 0 }}>
          <h3 className="card__title">{subscription.display_name}</h3>
          <p className="card__meta">{subscription.management_group || "管理グループなし"}</p>
        </div>
        <Badge icon={kind.icon}>{kind.label}</Badge>
      </div>
      <dl className="kv">
        <dt>Azure での名前</dt>
        <dd>{subscription.name}</dd>
        <dt>ID</dt>
        <dd className="mono">{subscription.id}</dd>
      </dl>
      <div className="card__foot">
        <LevelBadge level={subscription.level} />
        <a
          href={`https://portal.azure.com/#@/resource/subscriptions/${subscription.id}/overview`}
          target="_blank"
          rel="noreferrer"
        >
          Azure ポータルで開く
          <ArrowUpRight size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} />
        </a>
      </div>
    </article>
  );
}

/** 利用者ガイドを先に、なければ更新の新しい順に、いくつか見せる。 */
function RecentDocuments() {
  const documents = useDocuments();
  if (documents.isPending) return <Loading label="文書を読み込んでいます" rows={1} />;
  if (documents.isError) {
    return <ErrorState error={documents.error} onRetry={() => documents.refetch()} />;
  }
  const guides = documents.data.filter((document) => document.kind === "guide");
  const others = documents.data
    .filter((document) => document.kind !== "guide" && document.kind !== "decision")
    .sort((a, b) => b.updated.localeCompare(a.updated));
  const shown = [...guides, ...others].slice(0, 6);
  if (shown.length === 0) return <Empty title="文書がありません" />;
  return (
    <div className="card" style={{ padding: 8 }}>
      <ul className="linklist">
        {shown.map((document) => (
          <li key={document.id}>
            <Link to={`/docs/${document.id}`}>
              <BookOpen
                size={16}
                aria-hidden="true"
                style={{ color: "var(--text-3)", flex: "none" }}
              />
              <span>{document.title}</span>
              <span className="linklist__meta">{document.updated}</span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
