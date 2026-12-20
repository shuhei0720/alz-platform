// 台帳: 権限の一覧（FR-PRT-33）。Azure のロールの割り当てを、払い出しごとに並べ、だれが付けたものかを出す。
// IaC の外で付けたもの、相手が消えたものを見つけるのが目当て。変えるときは、使う人を変える申請に進む。
import { ChevronDown, ChevronRight, Download, Search } from "lucide-react";
import { Fragment, useMemo, useState } from "react";
import { Link } from "react-router";
import { type AccessRow, type Session, useAccessLedger } from "../api";
import { Badge } from "../components/Badge";
import { Tile } from "../components/Charts";
import { Empty, ErrorState, Loading } from "../components/States";
import { count, csvCell } from "../format";
import { closedReason } from "./Requests";

const STATUSES: Record<
  AccessRow["status"],
  { label: string; tone: "ok" | "info" | "warn" | "danger" | "neutral" }
> = {
  active: { label: "有効", tone: "ok" },
  orphaned: { label: "相手がいない", tone: "danger" },
  pending: { label: "作成待ち", tone: "info" },
};

const ORIGINS: Record<
  AccessRow["origin"],
  { label: string; tone: "ok" | "info" | "warn" | "danger" | "neutral" }
> = {
  definition: { label: "払い出しの定義", tone: "ok" },
  platform: { label: "基盤（IaC）", tone: "neutral" },
  azure: { label: "Azure のサービス", tone: "neutral" },
  manual: { label: "IaC の外", tone: "warn" },
};

const ROLES: Record<string, string> = {
  owner: "所有者",
  contributor: "共同作成者",
  reader: "閲覧者",
};

type Filter = { text: string; kind: string; origin: string; status: string };

export function AccessLedger({ session }: { session: Session }) {
  const ledger = useAccessLedger();
  const [filter, setFilter] = useState<Filter>({ text: "", kind: "", origin: "", status: "" });
  const all = ledger.data?.assignments;
  const rows = useMemo(() => (all ?? []).filter(matches(filter)), [all, filter]);
  const open = closedReason(session.platform) === "";

  if (ledger.isPending) return <Loading label="台帳を読み込んでいます" />;
  if (ledger.isError) return <ErrorState error={ledger.error} onRetry={() => ledger.refetch()} />;
  const { available, named } = ledger.data;
  const items = all ?? [];
  return (
    <section className="entry" aria-labelledby="access-title">
      <h2 className="entry__title" id="access-title">
        権限
      </h2>
      <div className="entry__body">
        <p>Azure のロールの割り当てを、だれが付けたものかで分けています。</p>
        <ul className="ledger__list">
          <li>
            払い出しの定義:
            払い出しの定義の「使う人」から、払い出しのパイプラインが付けたものです。変えるときは、使う人を変える申請を出します。
          </li>
          <li>
            基盤（IaC）: 基盤のパイプラインが付けたものと、基盤の
            ID（払い出しのパイプラインなど）のものです。
          </li>
          <li>Azure のサービス: ポリシーや Defender for Cloud が、自分の ID に付けたものです。</li>
          <li>
            IaC の外:
            それ以外の、だれかが手で付けたものです。続けて要るなら定義の使う人に移し、要らなければ外してください。
          </li>
        </ul>
        {session.user.admin ? null : (
          <p className="entry__note">
            管理グループから受け継ぐ権限（基盤の ID、ポリシーの ID）は、基盤管理者だけが見られます。
          </p>
        )}
      </div>
      {!available ? (
        <ErrorState
          error={new Error("Azure からロールの割り当てを読めませんでした。")}
          onRetry={() => ledger.refetch()}
        />
      ) : items.length === 0 ? (
        <Empty title="見られる権限がありません">
          <p>サブスクリプションのロールを持つと、そのサブスクリプションの権限が出ます。</p>
        </Empty>
      ) : (
        <>
          {!named && (
            <p className="callout" role="status">
              相手の名前を Entra ID から読めませんでした。オブジェクト ID で出しています。
            </p>
          )}
          <Counts rows={items} />
          <Filters rows={items} filter={filter} change={setFilter} />
          <div className="ledger__tools">
            <p className="entry__note" aria-live="polite">
              {count(rows.length)} 件を表示しています（全部で {count(items.length)} 件）。
            </p>
            <button
              type="button"
              className="button button--ghost"
              disabled={rows.length === 0}
              onClick={() => save(rows)}
            >
              <Download size={15} aria-hidden="true" /> CSV で保存
            </button>
          </div>
          {rows.length === 0 ? (
            <Empty title="当てはまる権限がありません">
              <p>絞り込みを変えてください。</p>
            </Empty>
          ) : (
            <Table rows={rows} open={open} />
          )}
        </>
      )}
    </section>
  );
}

/** 気にするもの（IaC の外、相手がいない、作成待ち）の数を、全部の数と並べる。 */
function Counts({ rows }: { rows: AccessRow[] }) {
  const manual = rows.filter((row) => row.origin === "manual").length;
  const shown = (["orphaned", "pending"] as const)
    .map((status) => ({ status, number: rows.filter((row) => row.status === status).length }))
    .filter((item) => item.number > 0);
  return (
    <ul className="tiles" aria-label="気にするものの数">
      <li>
        <Tile label="全部" value={`${count(rows.length)} 件`} />
      </li>
      {manual > 0 && (
        <li>
          <Tile label={ORIGINS.manual.label} value={`${count(manual)} 件`} />
        </li>
      )}
      {shown.map(({ status, number }) => (
        <li key={status}>
          <Tile label={STATUSES[status].label} value={`${count(number)} 件`} />
        </li>
      ))}
    </ul>
  );
}

function Filters({
  rows,
  filter,
  change,
}: {
  rows: AccessRow[];
  filter: Filter;
  change: (next: Filter) => void;
}) {
  const kinds = new Set(rows.map((row) => row.kind));
  const origins = (Object.keys(ORIGINS) as AccessRow["origin"][]).filter((origin) =>
    rows.some((row) => row.origin === origin),
  );
  const statuses = (Object.keys(STATUSES) as AccessRow["status"][]).filter((status) =>
    rows.some((row) => row.status === status),
  );
  return (
    <div className="ledger__filters">
      <label className="field ledger__search">
        <Search className="field__icon" size={15} aria-hidden="true" />
        <span className="visually-hidden">権限を探す</span>
        <input
          type="search"
          placeholder="相手、ロール、払い出し、スコープで探す"
          value={filter.text}
          onChange={(event) => change({ ...filter, text: event.target.value })}
        />
      </label>
      {kinds.size > 1 && (
        <label className="ledger__choice">
          範囲
          <select
            value={filter.kind}
            onChange={(event) => change({ ...filter, kind: event.target.value })}
          >
            <option value="">すべて</option>
            <option value="landing_zone">払い出しのもの</option>
            <option value="platform">基盤のもの</option>
          </select>
        </label>
      )}
      <label className="ledger__choice">
        付けたもの
        <select
          value={filter.origin}
          onChange={(event) => change({ ...filter, origin: event.target.value })}
        >
          <option value="">すべて</option>
          {origins.map((origin) => (
            <option key={origin} value={origin}>
              {ORIGINS[origin].label}
            </option>
          ))}
        </select>
      </label>
      <label className="ledger__choice">
        状態
        <select
          value={filter.status}
          onChange={(event) => change({ ...filter, status: event.target.value })}
        >
          <option value="">すべて</option>
          {statuses.map((status) => (
            <option key={status} value={status}>
              {STATUSES[status].label}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}

function Table({ rows, open }: { rows: AccessRow[]; open: boolean }) {
  const [expanded, setExpanded] = useState<string[]>([]);
  const toggle = (key: string) =>
    setExpanded(
      expanded.includes(key) ? expanded.filter((item) => item !== key) : [...expanded, key],
    );
  return (
    <table className="plain stack ledger">
      <caption className="visually-hidden">権限の台帳</caption>
      <thead>
        <tr>
          <th scope="col">相手</th>
          <th scope="col">ロール</th>
          <th scope="col">範囲</th>
          <th scope="col">付けたもの</th>
          <th scope="col">状態</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const key = `${row.scope}/${row.name}`;
          const shown = expanded.includes(key);
          const more = `access-more-${row.name.replaceAll(/[^a-z0-9-]/g, "-")}`;
          return (
            <Fragment key={key}>
              <tr data-open={shown}>
                <th scope="row" className="plain__wrap">
                  <button
                    type="button"
                    className="ledger__toggle"
                    aria-expanded={shown}
                    aria-controls={more}
                    onClick={() => toggle(key)}
                  >
                    {shown ? (
                      <ChevronDown size={15} aria-hidden="true" />
                    ) : (
                      <ChevronRight size={15} aria-hidden="true" />
                    )}
                    <span className="ledger__name">{whoOf(row)}</span>
                  </button>
                  <span className="muted ledger__sub">{typeOf(row)}</span>
                </th>
                <td data-label="ロール" className="plain__wrap">
                  {row.role}
                </td>
                <td data-label="範囲" className="plain__wrap">
                  {rangeOf(row)}
                  <span className="ledger__line muted">{scopeOf(row)}</span>
                </td>
                <td data-label="付けたもの">
                  <Badge tone={ORIGINS[row.origin].tone}>{ORIGINS[row.origin].label}</Badge>
                </td>
                <td data-label="状態">
                  <Badge tone={STATUSES[row.status].tone}>{STATUSES[row.status].label}</Badge>
                </td>
              </tr>
              {shown && (
                <tr className="ledger__more" id={more}>
                  <td colSpan={5}>
                    <Details row={row} open={open} />
                  </td>
                </tr>
              )}
            </Fragment>
          );
        })}
      </tbody>
    </table>
  );
}

function Details({ row, open }: { row: AccessRow; open: boolean }) {
  const { principal, entry } = row;
  // チームのアプリは、そのチームの画面に、アプリの登録が出る。
  const team = principal.team || principal.application?.split("/")[0];
  // 作成待ちのものは、相手ができるのを待っている。
  const maker = principal.application ? "チームのアプリの登録" : "チームのグループ";
  return (
    <>
      <dl className="kv">
        <dt>相手</dt>
        <dd>
          {whoOf(row)}（{typeOf(row)}）
          {team && (
            <>
              {" "}
              › <Link to={`/teams/${team}`}>チームの画面</Link>
            </>
          )}
        </dd>
        {principal.detail && (
          <>
            <dt>サインインの名前</dt>
            <dd className="mono">{principal.detail}</dd>
          </>
        )}
        {principal.id && (
          <>
            <dt>オブジェクト ID</dt>
            <dd className="mono">{principal.id}</dd>
          </>
        )}
        {principal.resource && (
          <>
            <dt>ID の元のリソース</dt>
            <dd className="mono ledger__path">{principal.resource}</dd>
          </>
        )}
        <dt>ロール</dt>
        <dd>
          {row.role}
          {row.custom_role && "（基盤が作ったロール）"}
          {row.conditioned && "（条件つき）"}
        </dd>
        <dt>スコープ</dt>
        <dd className="mono ledger__path">{row.scope}</dd>
        {entry && (
          <>
            <dt>定義の書き方</dt>
            <dd>
              {entryName(entry)}に{ROLES[entry.role] ?? entry.role}
              {entry.zone && `（カスタムの Private DNS ゾーン ${entry.zone} のレコード）`}
            </dd>
          </>
        )}
        {row.created && (
          <>
            <dt>付けた日</dt>
            <dd>{row.created}</dd>
          </>
        )}
      </dl>
      {row.origin === "manual" && row.status !== "orphaned" && (
        <p className="muted">
          IaC
          の外で付けたものです。続けて要るなら、払い出しの定義の使う人に書く申請を出してください。要らなければ、Azure
          ポータルなどで外してください。
        </p>
      )}
      {row.status === "orphaned" && (
        <p className="muted">
          相手が Entra ID
          にいません（消した人、グループ、ID）。割り当てだけが残っているので、外してください。
        </p>
      )}
      {row.status === "pending" && (
        <p className="muted">
          定義にはありますが、Azure にはまだありません。{maker}
          ができると、払い出しのパイプラインが付けます。
        </p>
      )}
      <p className="entry__foot">
        {row.subscription_id && row.kind === "landing_zone" && (
          <Link to={`/subscriptions/${row.subscription_id}`}>このサブスクリプション</Link>
        )}
        {open && row.can_request && (
          <Link to={`/requests/new/access?landing_zone=${encodeURIComponent(row.landing_zone)}`}>
            使う人を変える
          </Link>
        )}
      </p>
    </>
  );
}

function whoOf(row: AccessRow) {
  const { principal } = row;
  if (principal.team) return `チーム ${principal.team}`;
  if (principal.application) return `アプリ ${principal.application}`;
  return principal.display_name || principal.id || "（不明）";
}

/** 払い出しの定義の、使う人の書き方。 */
function entryName(entry: NonNullable<AccessRow["entry"]>) {
  if (entry.team) return `チーム ${entry.team}`;
  if (entry.application) return `アプリ ${entry.application}`;
  return `オブジェクト ID ${entry.principal_id}`;
}

function typeOf(row: AccessRow) {
  const { principal } = row;
  if (principal.type === "User") return "ユーザー";
  if (principal.type === "Group") return "グループ";
  if (principal.type === "ForeignGroup") return "ほかのテナントのグループ";
  if (principal.type === "ServicePrincipal") {
    if (principal.service_type === "ManagedIdentity") return "マネージド ID";
    if (principal.microsoft) return "Microsoft のアプリ";
    return "アプリ";
  }
  return "不明";
}

function rangeOf(row: AccessRow) {
  if (row.kind === "landing_zone") return row.display_name || row.landing_zone;
  return row.display_name ? `基盤（${row.display_name}）` : "基盤";
}

function scopeOf(row: AccessRow) {
  switch (row.scope_kind) {
    case "subscription":
      return "サブスクリプション全体";
    case "resource_group":
      return `リソースグループ ${row.scope_name}`;
    case "resource":
      return row.resource_type === "microsoft.network/privatednszones"
        ? `Private DNS ゾーン ${row.scope_name}`
        : `リソース ${row.scope_name}`;
    case "management_group":
      return `管理グループ ${row.scope_name}`;
    default:
      return "テナントのルート";
  }
}

function matches(filter: Filter) {
  const words = filter.text.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return (row: AccessRow) => {
    if (filter.kind && row.kind !== filter.kind) return false;
    if (filter.origin && row.origin !== filter.origin) return false;
    if (filter.status && row.status !== filter.status) return false;
    const haystack = [
      whoOf(row),
      row.principal.detail,
      row.principal.id,
      row.role,
      row.landing_zone,
      row.display_name,
      scopeOf(row),
    ]
      .join(" ")
      .toLowerCase();
    return words.every((word) => haystack.includes(word));
  };
}

/** 表示している行を、CSV で保存する。表計算ソフトが日本語を読めるよう、先頭に BOM を付ける。 */
function save(rows: AccessRow[]) {
  const head = [
    "相手",
    "相手の種類",
    "サインインの名前",
    "オブジェクト ID",
    "ロール",
    "範囲",
    "払い出しの名前",
    "スコープ",
    "付けたもの",
    "状態",
    "付けた日",
  ];
  const body = rows.map((row) => [
    whoOf(row),
    typeOf(row),
    row.principal.detail ?? "",
    row.principal.id,
    row.role,
    rangeOf(row),
    row.landing_zone,
    row.scope,
    ORIGINS[row.origin].label,
    STATUSES[row.status].label,
    row.created,
  ]);
  const text = [head, ...body].map((line) => line.map(csvCell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff", text], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `role-assignments-${new Date().toISOString().slice(0, 10)}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}
