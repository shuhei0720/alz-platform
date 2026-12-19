// 申請の一覧。自分が出したもの。基盤管理者には、全員の分を出し、承認を待っているものを先に並べる。
import {
  Ban,
  Check,
  CircleDashed,
  Hourglass,
  KeyRound,
  type LucideIcon,
  MessageCircle,
  PenLine,
  Undo2,
  X,
} from "lucide-react";
import { Link } from "react-router";
import { type RequestItem, type RequestState, type Session, useRequests } from "../api";
import { Badge } from "../components/Badge";
import { Callout } from "../components/Callout";
import { Empty, ErrorState, Loading } from "../components/States";

const STATES: Record<
  RequestState,
  { label: string; tone: "neutral" | "ok" | "warn" | "danger" | "info"; icon: LucideIcon }
> = {
  checking: { label: "検査中", tone: "info", icon: CircleDashed },
  check_failed: { label: "検査で失敗", tone: "danger", icon: X },
  waiting: { label: "承認待ち", tone: "warn", icon: Hourglass },
  applying: { label: "適用中", tone: "info", icon: CircleDashed },
  ready: { label: "受け取り待ち", tone: "warn", icon: KeyRound },
  done: { label: "完了", tone: "ok", icon: Check },
  apply_failed: { label: "適用で失敗", tone: "danger", icon: X },
  rejected: { label: "差し戻し", tone: "danger", icon: Undo2 },
  withdrawn: { label: "取り下げ", tone: "neutral", icon: Ban },
  not_sent: { label: "出せなかった", tone: "danger", icon: X },
  open: { label: "回答待ち", tone: "warn", icon: MessageCircle },
  answered: { label: "回答済み", tone: "ok", icon: Check },
};

/** まだ終わっていない状態。 */
export const UNFINISHED: RequestState[] = [
  "checking",
  "check_failed",
  "waiting",
  "applying",
  "ready",
  "apply_failed",
  "open",
];

const WHEN = new Intl.DateTimeFormat("ja-JP", { dateStyle: "medium", timeStyle: "short" });

export function when(at: string) {
  return <time dateTime={at}>{WHEN.format(new Date(at))}</time>;
}

export function RequestBadge({ state }: { state: RequestState }) {
  const { label, tone, icon } = STATES[state];
  return (
    <Badge tone={tone} icon={icon}>
      {label}
    </Badge>
  );
}

/**
 * 申請を受け付けられない理由。受け付けられるときは、空。
 * 基盤の設定を変える申請（`settings`）は、基盤がデプロイされていなくても、受け付ける。
 */
export function closedReason(platform: Session["platform"], settings = false) {
  if (platform.github_app !== "installed") {
    return "初期設定（GitHub との連携）が済むまで、申請は受け付けられません。";
  }
  if (platform.operation) {
    return "基盤のデプロイか削除が動いています。終わるまで、申請は受け付けられません。";
  }
  if (!platform.deployed && !settings) {
    return "基盤がデプロイされていません。基盤管理者が基盤をデプロイすると、申請できるようになります。";
  }
  return "";
}

/** 申請の呼び名。「VNet の払い出しと拡張（営業ポータル）」の形。基盤の設定には、対象の名前がない。 */
export function nameOf(item: RequestItem) {
  if (item.kind === "inquiry") return item.display_name;
  const target = item.display_name || item.landing_zone || item.team;
  return target ? `${item.title}（${target}）` : item.title;
}

export function Requests({ session }: { session: Session }) {
  const { user, platform } = session;
  const requests = useRequests();
  const closed = closedReason(platform);
  return (
    <>
      <header className="entry">
        <h1 className="entry__title">申請</h1>
        <div className="entry__body">
          <p>
            サブスクリプションの払い出し、VNet、権限、予算、ポリシーの適用除外などを、ここから申請します。申請は、基盤管理者が承認すると、自動で適用されます。
          </p>
          <p className="steps__actions">
            <Link className="button" to="/requests/new">
              <PenLine size={15} aria-hidden="true" />
              新しい申請を出す
            </Link>
          </p>
        </div>
      </header>

      {closed && (
        <Callout tone="warn" title="いまは、申請を受け付けていません">
          <p>{closed} これまでの申請を見ることと、問い合わせは、できます。</p>
        </Callout>
      )}

      {requests.isPending ? (
        <Loading label="申請を読み込んでいます" />
      ) : requests.isError ? (
        <ErrorState error={requests.error} onRetry={() => requests.refetch()} />
      ) : (
        <Lists items={requests.data} admin={user.admin} />
      )}
    </>
  );
}

function Lists({ items, admin }: { items: RequestItem[]; admin: boolean }) {
  // 基盤管理者が決めるもの。承認を待っている申請と、答えを待っている問い合わせ。
  const waiting = items.filter((item) => item.state === "waiting" || item.state === "open");
  return (
    <>
      {admin && (
        <section className="entry" aria-labelledby="waiting-title">
          <h2 className="entry__title" id="waiting-title">
            あなたの対応を待っているもの
          </h2>
          <p className="entry__note">検査に通った申請と、まだ答えていない問い合わせ</p>
          <div className="entry__body">
            {waiting.length === 0 ? (
              <p>いまは、ありません。</p>
            ) : (
              <Table items={waiting} admin label="対応を待っているもの" />
            )}
          </div>
        </section>
      )}
      <section className="entry" aria-labelledby="all-title">
        <h2 className="entry__title" id="all-title">
          {admin ? "すべての申請" : "あなたの申請"}
        </h2>
        <p className="entry__note">新しい順</p>
        <div className="entry__body">
          {items.length === 0 ? (
            <Empty title="申請は、まだありません">
              <p>「新しい申請を出す」から、始められます。</p>
            </Empty>
          ) : (
            <Table items={items} admin={admin} label={admin ? "すべての申請" : "あなたの申請"} />
          )}
        </div>
      </section>
    </>
  );
}

function Table({ items, admin, label }: { items: RequestItem[]; admin: boolean; label: string }) {
  return (
    <table className="plain stack" aria-label={label}>
      <thead>
        <tr>
          <th scope="col">申請</th>
          <th scope="col">番号</th>
          {admin && <th scope="col">だれが</th>}
          <th scope="col">いつ</th>
          <th scope="col">状態</th>
        </tr>
      </thead>
      <tbody>
        {items.map((item) => (
          <tr key={item.id}>
            <th scope="row" className="plain__wrap">
              <Link to={`/requests/${item.id}`}>{nameOf(item)}</Link>
            </th>
            <td data-label="番号" className="mono">
              {item.id}
            </td>
            {admin && <td data-label="だれが">{item.who}</td>}
            <td data-label="いつ">{when(item.at)}</td>
            <td data-label="状態">
              <RequestBadge state={item.state} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
