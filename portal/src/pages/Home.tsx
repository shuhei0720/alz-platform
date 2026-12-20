import { ArrowUpRight, Building2, Layers, PenLine, Search, Sparkles } from "lucide-react";
import { Link } from "react-router";
import {
  type AppState,
  type Insight,
  type Notice,
  type NoticeItem,
  type Session,
  type Subscription,
  useDocuments,
  useInsights,
  useNotices,
  useRequests,
  useSubscriptions,
} from "../api";
import { Badge, LevelBadge } from "../components/Badge";
import { Callout } from "../components/Callout";
import { Module, Side } from "../components/Frame";
import { Empty, ErrorState, Loading } from "../components/States";
import { money } from "../format";
import { closedReason, nameOf, RequestBadge, UNFINISHED } from "./Requests";

const TODAY = new Intl.DateTimeFormat("ja-JP", { dateStyle: "full" });
const CHECKED = new Intl.DateTimeFormat("ja-JP", { dateStyle: "long", timeStyle: "short" });
/** お知らせの、サブスクリプションごとに並べる項目の数。 */
const NOTICE_ITEMS = 5;

/** 初期設定が残っている状態。確かめられないとき（unknown）は、知らせない。 */
const SETUP_LEFT: AppState[] = ["none", "created", "lost"];

export function Home({ session }: { session: Session }) {
  const { user, platform } = session;
  const now = new Date();
  return (
    <>
      <Side>
        <RecentDocuments />
      </Side>

      <header className="entry">
        <p className="entry__stamp">
          <time className="entry__date" dateTime={now.toISOString().slice(0, 10)}>
            {TODAY.format(now)}
          </time>
        </p>
        <h1 className="entry__title">{user.name} さん、こんにちは</h1>
        <div className="entry__body">
          <p>
            {platform.name}{" "}
            の利用者向けの窓口です。自分のサブスクリプションの状態を確かめ、申請を出し、基盤の決まりと使い方を調べられます。
          </p>
        </div>
      </header>

      {user.admin && SETUP_LEFT.includes(platform.github_app) && (
        <Callout tone="warn" title="初期設定が済んでいません">
          <p>
            GitHub との連携がまだです。<Link to="/admin">管理の画面</Link>
            で進めてください。済むまで、申請と、基盤のデプロイは使えません。
          </p>
        </Callout>
      )}
      {user.admin && platform.github_app === "installed" && platform.main_protected === false && (
        <Callout tone="warn" title="main が保護されていません">
          <p>
            ポータルが乗っ取られたときの守りが、まだ効いていません。
            <Link to="/admin">管理の画面</Link>の、初期設定の 3 つ目の手順を済ませてください。
          </p>
        </Callout>
      )}
      {platform.operation ? (
        <Callout
          title={
            platform.operation.action === "destroy"
              ? "基盤を削除しています"
              : "基盤をデプロイしています"
          }
        >
          <p>
            終わるまで、申請は受け付けません。
            {user.admin && (
              <>
                進み具合は、<Link to="/admin">管理の画面</Link>で確かめられます。
              </>
            )}
          </p>
        </Callout>
      ) : (
        !platform.deployed && (
          <NotDeployed admin={user.admin} ready={platform.github_app === "installed"} />
        )
      )}

      <OpenRequests admin={user.admin} />
      {platform.deployed && <Notices admin={user.admin} />}

      <section className="entry" aria-labelledby="subscriptions-title">
        <h2 className="entry__title" id="subscriptions-title">
          {user.admin ? "すべてのサブスクリプション" : "あなたのサブスクリプション"}
        </h2>
        <p className="entry__note">
          {user.admin
            ? "最上位の管理グループの下にあるものを表示しています"
            : "Azure のロールを持っているものを表示しています"}
        </p>
        <div className="entry__body">
          <Subscriptions admin={user.admin} open={closedReason(platform) === ""} />
        </div>
      </section>
    </>
  );
}

/** 基盤がないことの知らせ。基盤管理者には、デプロイできるとき（初期設定が済んだ後）だけ、行き先を出す。 */
function NotDeployed({ admin, ready }: { admin: boolean; ready: boolean }) {
  return (
    <Callout tone="warn" title="基盤はデプロイされていません">
      {admin ? (
        <p>
          管理グループの階層、ポリシー、共有ネットワークがない状態です。申請と、費用・準拠の表示は止めています。文書は、このまま見られます。
          {ready && (
            <>
              基盤は、<Link to="/admin">管理の画面</Link>からデプロイできます。
            </>
          )}
        </p>
      ) : (
        <p>
          いまは申請を受け付けていません。基盤管理者が基盤をデプロイすると、使えるようになります。文書は、このまま見られます。
        </p>
      )}
    </Callout>
  );
}

/** まだ終わっていない申請。基盤管理者には、対応を待っているものの数を知らせる。 */
function OpenRequests({ admin }: { admin: boolean }) {
  const requests = useRequests();
  if (!requests.data) return null;
  const waiting = requests.data.filter((item) => item.state === "waiting" || item.state === "open");
  const mine = requests.data.filter((item) => item.mine && UNFINISHED.includes(item.state));
  return (
    <>
      {admin && waiting.length > 0 && (
        <Callout tone="warn" title={`あなたの対応を待っている申請が、${waiting.length} 件あります`}>
          <p>
            <Link to="/requests">申請の一覧</Link>
            で、内容を確かめて、承認するか、差し戻してください。
          </p>
        </Callout>
      )}
      {mine.length > 0 && (
        <section className="entry" aria-labelledby="requests-title">
          <h2 className="entry__title" id="requests-title">
            進行中の申請
          </h2>
          <p className="entry__note">あなたが出して、まだ終わっていないもの</p>
          <div className="entry__body">
            <ul className="linklist">
              {mine.map((item) => (
                <li key={item.id}>
                  <Link to={`/requests/${item.id}`}>{nameOf(item)}</Link>
                  <span className="linklist__meta">
                    <RequestBadge state={item.state} />
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      )}
    </>
  );
}

/** 定期通知のお知らせ。担当のサブスクリプションの、リスクの高い項目。前回からの新しいものに印を付ける。 */
function Notices({ admin }: { admin: boolean }) {
  const notices = useNotices(true);
  // まだ一度も確かめていない（定期通知が動いていない）か、読めないときは、出さない。
  if (!notices.data?.checked_at) return null;
  const { checked_at, notices: found } = notices.data;
  return (
    <section className="entry" aria-labelledby="notices-title">
      <h2 className="entry__title" id="notices-title">
        お知らせ
      </h2>
      <p className="entry__note">
        リスクの高い項目（<time dateTime={checked_at}>{CHECKED.format(new Date(checked_at))}</time>{" "}
        に確かめたもの）
      </p>
      <div className="entry__body">
        {found.length === 0 ? (
          <p>あなたのサブスクリプションに、リスクの高い項目はありません。</p>
        ) : (
          found.map((notice) => (
            <NoticeCard key={notice.subscription_id} notice={notice} admin={admin} />
          ))
        )}
      </div>
    </section>
  );
}

function NoticeCard({ notice, admin }: { notice: Notice; admin: boolean }) {
  const base = `/subscriptions/${notice.subscription_id}`;
  const rest = notice.items.length - NOTICE_ITEMS;
  return (
    // サブスクリプションの札（article）とは分けて、区切り（section）にする。
    <section className="notice" aria-label={notice.display_name}>
      <h3 className="notice__title">
        <Link to={`${base}?tab=security`}>{notice.display_name}</Link>
        <span className="notice__count">{notice.items.length} 件</span>
        {notice.new > 0 && (
          <Badge tone="warn" icon={Sparkles}>
            新しいもの {notice.new} 件
          </Badge>
        )}
      </h3>
      <ul className="linklist">
        {notice.items.slice(0, NOTICE_ITEMS).map((item) => (
          <li key={`${item.kind}:${item.key}`}>
            {item.new && <Badge tone="warn">新</Badge>}
            <Link to={noticeLink(base, item)}>{item.title}</Link>
            <span className="linklist__meta">{noticeMeta(item)}</span>
          </li>
        ))}
      </ul>
      {rest > 0 && <p className="notice__more">ほか {rest} 件</p>}
      {admin && (
        <p className="notice__more">
          <Link to={`/admin/investigate?q=${encodeURIComponent(investigation(notice))}`}>
            <Search size={13} aria-hidden="true" />
            この件を調査する
          </Link>
        </p>
      )}
    </section>
  );
}

/** 項目を開く先。適用除外は期限の分かる台帳、ほかはサブスクリプションの画面のタブ。 */
function noticeLink(base: string, item: NoticeItem) {
  if (item.kind === "exemption") return "/ledger/exemptions";
  return `${base}?tab=${item.kind === "security" ? "security" : "compliance"}`;
}

function noticeMeta(item: NoticeItem) {
  if (item.kind === "exemption") {
    const left = item.days_left ?? 0;
    return `適用除外・期限 ${item.expires}（${left < 0 ? "過ぎています" : `あと ${left} 日`}）`;
  }
  return `${item.kind === "security" ? "セキュリティ" : "ポリシー"}・リソース ${item.total} 件`;
}

/** お知らせから開く調査の、はじめの質問（FR-AGT-07）。 */
function investigation(notice: Notice) {
  const items = notice.items
    .slice(0, 10)
    .map((item) => `- ${item.title}（${noticeMeta(item)}${item.new ? "、新しいもの" : ""}）`);
  return [
    `${notice.display_name}（サブスクリプション ${notice.subscription_id}）に、リスクの高い項目が出ています。`,
    ...items,
    "いつから出ているか、影響の範囲、考えられる原因、次にやることを調べてください。",
  ].join("\n");
}

function Subscriptions({ admin, open }: { admin: boolean; open: boolean }) {
  const subscriptions = useSubscriptions();
  // 費用やスコアが読めなくても、一覧は出す。
  const insights = useInsights();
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
    <ul className="grid">
      {subscriptions.data.map((subscription) => (
        <li key={subscription.id}>
          <SubscriptionCard
            subscription={subscription}
            open={open}
            insight={insights.data?.[subscription.id]}
          />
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

function SubscriptionCard({
  subscription,
  open,
  insight,
}: {
  subscription: Subscription;
  open: boolean;
  /** 費用、スコア、件数。基盤がない間と、読めないときは、ない。 */
  insight: Insight | undefined;
}) {
  const kind = KINDS[subscription.kind];
  // 申請できるのは、払い出したもので、所有者か共同作成者のロールを持っているとき。
  const requestable = open && subscription.landing_zone !== "" && subscription.can_request;
  return (
    <article className="card" aria-label={subscription.display_name}>
      <div className="card__head">
        <div style={{ minWidth: 0 }}>
          <h3 className="card__title">
            <Link to={`/subscriptions/${subscription.id}`}>{subscription.display_name}</Link>
          </h3>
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
      {insight && (
        <dl className="stats">
          <div>
            <dt>今月の費用</dt>
            <dd>
              {insight.cost.state === "ready"
                ? money(insight.cost.total, insight.cost.currency)
                : insight.cost.state === "pending"
                  ? "集計中"
                  : "—"}
            </dd>
          </div>
          <div>
            <dt>スコア</dt>
            <dd>{insight.score === null ? "—" : `${insight.score}%`}</dd>
          </div>
          <div>
            <dt>非準拠</dt>
            <dd>{insight.noncompliant} 件</dd>
          </div>
          <div>
            <dt>推奨事項</dt>
            <dd>{insight.advisor} 件</dd>
          </div>
        </dl>
      )}
      <div className="card__foot">
        <LevelBadge level={subscription.level} />
        {insight && <Link to={`/subscriptions/${subscription.id}`}>費用と準拠を見る</Link>}
        {requestable && (
          <Link to={`/requests/new?landing_zone=${subscription.landing_zone}`}>
            <PenLine size={14} aria-hidden="true" style={{ verticalAlign: "-2px" }} /> 申請する
          </Link>
        )}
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

/** サイドバーの「最近の文書」。利用者ガイドを先に、あとは更新の新しい順に、いくつか見せる。 */
function RecentDocuments() {
  const documents = useDocuments();
  if (!documents.data) return null;
  const guides = documents.data.filter((document) => document.kind === "guide");
  const others = documents.data
    .filter((document) => document.kind !== "guide" && document.kind !== "decision")
    .sort((a, b) => b.updated.localeCompare(a.updated));
  const shown = [...guides, ...others].slice(0, 6);
  if (shown.length === 0) return null;
  return (
    <Module title="最近の文書" nav>
      <ul className="module__list">
        {shown.map((document) => (
          <li key={document.id}>
            <Link to={`/docs/${document.id}`}>{document.title}</Link>
            <span className="module__meta">{document.updated}</span>
          </li>
        ))}
      </ul>
      <p className="module__more">
        <Link to="/docs">すべての文書を見る</Link>
      </p>
    </Module>
  );
}
