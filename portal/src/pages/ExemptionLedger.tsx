// 台帳: ポリシーの適用除外の一覧（FR-PRT-32）。払い出しごとに申請で作ったものと、基盤全体のもの（MCSB）を並べる。
// 変えるときは、申請に進む。台帳は直接は書き換えない。
import { ChevronDown, ChevronRight, Download, Search } from "lucide-react";
import { Fragment, useMemo, useState } from "react";
import { Link } from "react-router";
import { type ExemptionRow, type Session, useExemptionLedger } from "../api";
import { Badge } from "../components/Badge";
import { Tile } from "../components/Charts";
import { Empty, ErrorState, Loading } from "../components/States";
import { count, csvCell } from "../format";
import { closedReason } from "./Requests";

const STATUSES: Record<
  ExemptionRow["status"],
  { label: string; tone: "ok" | "info" | "warn" | "danger" | "neutral" }
> = {
  active: { label: "有効", tone: "ok" },
  expiring: { label: "期限が近い", tone: "warn" },
  expired: { label: "期限切れ", tone: "danger" },
  pending: { label: "作成待ち", tone: "info" },
  stopped: { label: "廃止のため止めている", tone: "neutral" },
};

const CATEGORIES: Record<ExemptionRow["category"], string> = {
  waiver: "承知のうえで受け入れる（waiver）",
  mitigated: "別の方法で満たしている（mitigated）",
};

const ORIGINS: Record<ExemptionRow["origin"], string> = {
  request: "払い出しの申請",
  added: "基盤管理者の申請",
  design: "基盤の設計",
  auto: "ALZ の割り当てと重なるもの",
};

type Filter = { text: string; kind: string; status: string };

export function ExemptionLedger({ session }: { session: Session }) {
  const ledger = useExemptionLedger();
  const [filter, setFilter] = useState<Filter>({ text: "", kind: "", status: "" });
  const all = ledger.data?.exemptions;
  const rows = useMemo(() => (all ?? []).filter(matches(filter)), [all, filter]);
  const open = closedReason(session.platform) === "";

  if (ledger.isPending) return <Loading label="台帳を読み込んでいます" />;
  if (ledger.isError) return <ErrorState error={ledger.error} onRetry={() => ledger.refetch()} />;
  const { warn_days } = ledger.data;
  const items = all ?? [];
  return (
    <section className="entry" aria-labelledby="exemptions-title">
      <h2 className="entry__title" id="exemptions-title">
        適用除外
      </h2>
      <div className="entry__body">
        <ul className="ledger__list">
          <li>
            払い出しのもの:
            払い出しの定義に書いた適用除外です。所有者と共同作成者が申請で足し、変え、外します。期限を書いたものは、期限の日の終わりまで効き、過ぎると消えます。
            期限の {warn_days} 日前から「期限が近い」になり、基盤管理者に知らせます。
          </li>
          <li>
            基盤全体のもの: どの払い出しにも掛かる、MCSB（Defender for Cloud
            の推奨事項のもと）の適用除外です。基盤管理者が決めます。
          </li>
        </ul>
        <p>
          書き方と考え方は、<Link to="/docs/GUIDE-002">基盤の決まりと適用除外</Link>にあります。
        </p>
      </div>
      {items.length === 0 ? (
        <Empty title="見られる適用除外がありません">
          <p>払い出しの定義に適用除外を書くか、基盤をデプロイすると出ます。</p>
        </Empty>
      ) : (
        <>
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
            <Empty title="当てはまる適用除外がありません">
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

/** 状態ごとの数。気にするもの（期限が近い、期限切れ、作成待ち）だけを、全部の数と並べる。 */
function Counts({ rows }: { rows: ExemptionRow[] }) {
  const shown = (["expiring", "expired", "pending"] as const)
    .map((status) => ({ status, number: rows.filter((row) => row.status === status).length }))
    .filter((item) => item.number > 0);
  return (
    <ul className="tiles" aria-label="状態ごとの数">
      <li>
        <Tile label="全部" value={`${count(rows.length)} 件`} />
      </li>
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
  rows: ExemptionRow[];
  filter: Filter;
  change: (next: Filter) => void;
}) {
  const statuses = [...new Set(rows.map((row) => row.status))];
  return (
    <div className="ledger__filters">
      <label className="field ledger__search">
        <Search className="field__icon" size={15} aria-hidden="true" />
        <span className="visually-hidden">適用除外を探す</span>
        <input
          type="search"
          placeholder="名前、払い出し、割り当て、ポリシーで探す"
          value={filter.text}
          onChange={(event) => change({ ...filter, text: event.target.value })}
        />
      </label>
      <label className="ledger__choice">
        範囲
        <select
          value={filter.kind}
          onChange={(event) => change({ ...filter, kind: event.target.value })}
        >
          <option value="">すべて</option>
          <option value="landing_zone">払い出しのもの</option>
          <option value="platform">基盤全体のもの</option>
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

function Table({ rows, open }: { rows: ExemptionRow[]; open: boolean }) {
  const [expanded, setExpanded] = useState<string[]>([]);
  const toggle = (key: string) =>
    setExpanded(
      expanded.includes(key) ? expanded.filter((item) => item !== key) : [...expanded, key],
    );
  return (
    <table className="plain stack ledger">
      <caption className="visually-hidden">適用除外の台帳</caption>
      <thead>
        <tr>
          <th scope="col">適用除外</th>
          <th scope="col">範囲</th>
          <th scope="col">対象</th>
          <th scope="col">状態</th>
          <th scope="col">期限</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const key = keyOf(row);
          const shown = expanded.includes(key);
          const more = `exemption-more-${key.replaceAll(/[^a-z0-9-]/g, "-")}`;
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
                    <span className="mono">{row.name}</span>
                  </button>
                </th>
                <td data-label="範囲">{scopeOf(row)}</td>
                <td data-label="対象" className="plain__wrap">
                  {targetOf(row)}
                </td>
                <td data-label="状態">
                  <Badge tone={STATUSES[row.status].tone}>{STATUSES[row.status].label}</Badge>
                </td>
                <td data-label="期限">{expiryOf(row)}</td>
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

function Details({ row, open }: { row: ExemptionRow; open: boolean }) {
  return (
    <>
      <dl className="kv">
        <dt>範囲</dt>
        <dd>
          {scopeOf(row)}
          {row.resource_group && (
            <>
              {" "}
              › リソースグループ <span className="mono">{row.resource_group}</span>
            </>
          )}
          {row.resource && (
            <>
              {" "}
              › <span className="mono">{row.resource}</span>
            </>
          )}
        </dd>
        {row.subscription_id && (
          <>
            <dt>サブスクリプション ID</dt>
            <dd className="mono">{row.subscription_id}</dd>
          </>
        )}
        <dt>対象</dt>
        <dd>{targetOf(row)}</dd>
        <dt>ポリシー</dt>
        <dd>
          {row.policies.length === 0 ? (
            "割り当ての全体"
          ) : (
            <ul className="ledger__list">
              {row.policies.map((policy) => (
                <li key={policy.id}>{policy.title}</li>
              ))}
            </ul>
          )}
        </dd>
        <dt>区分</dt>
        <dd>{CATEGORIES[row.category]}</dd>
        <dt>理由</dt>
        <dd>{row.reason}</dd>
        <dt>決めたところ</dt>
        <dd>{ORIGINS[row.origin]}</dd>
      </dl>
      {row.status === "expired" && (
        <p className="muted">
          期限を過ぎたので、効いていません。次に払い出しのパイプラインが動くと、Azure
          から消えます。続けて要るときは、期限を延ばす申請を出します。
        </p>
      )}
      {row.status === "pending" && (
        <p className="muted">
          定義にはありますが、Azure にはまだありません。払い出しのパイプラインが動くと、作られます。
        </p>
      )}
      <p className="entry__foot">
        {row.subscription_id && (
          <Link to={`/subscriptions/${row.subscription_id}?tab=compliance`}>
            このサブスクリプションの準拠
          </Link>
        )}
        {open && row.can_request && (
          <Link to={`/requests/new/exemption?landing_zone=${encodeURIComponent(row.landing_zone)}`}>
            変える・外す・期限を延ばす
          </Link>
        )}
      </p>
    </>
  );
}

function scopeOf(row: ExemptionRow) {
  if (row.kind === "platform") {
    return row.scope === "root" ? "基盤全体" : `基盤全体（${row.scope}）`;
  }
  return row.display_name || row.landing_zone;
}

function targetOf(row: ExemptionRow) {
  if (row.mcsb) return `MCSB のポリシー ${count(row.policies.length)} 件`;
  return row.assignment;
}

function expiryOf(row: ExemptionRow) {
  if (!row.expires) return "なし";
  if (row.days_left === null) return row.expires;
  if (row.days_left < 0) return `${row.expires}（過ぎた）`;
  return `${row.expires}（あと ${count(row.days_left)} 日）`;
}

function keyOf(row: ExemptionRow) {
  return `${row.kind}/${row.landing_zone || row.scope || ""}/${row.name}`;
}

function matches(filter: Filter) {
  const words = filter.text.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return (row: ExemptionRow) => {
    if (filter.kind && row.kind !== filter.kind) return false;
    if (filter.status && row.status !== filter.status) return false;
    const haystack = [
      row.name,
      row.landing_zone,
      row.display_name,
      row.assignment,
      row.resource_group,
      ...row.policies.map((policy) => policy.title),
    ]
      .join(" ")
      .toLowerCase();
    return words.every((word) => haystack.includes(word));
  };
}

/** 表示している行を、CSV で保存する。表計算ソフトが日本語を読めるよう、先頭に BOM を付ける。 */
function save(rows: ExemptionRow[]) {
  const head = [
    "名前",
    "範囲",
    "払い出しの名前",
    "リソースグループ",
    "リソース",
    "対象",
    "ポリシー",
    "区分",
    "期限",
    "状態",
    "理由",
    "決めたところ",
  ];
  const body = rows.map((row) => [
    row.name,
    scopeOf(row),
    row.landing_zone,
    row.resource_group,
    row.resource,
    targetOf(row),
    row.policies.map((policy) => policy.title).join(" / "),
    row.category,
    row.expires,
    STATUSES[row.status].label,
    row.reason,
    ORIGINS[row.origin],
  ]);
  const text = [head, ...body].map((line) => line.map(csvCell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff", text], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `policy-exemptions-${new Date().toISOString().slice(0, 10)}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}
