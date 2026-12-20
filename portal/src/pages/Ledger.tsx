// 台帳。サブスクリプションの一覧（FR-PRT-30）、Private DNS ゾーン（FR-PRT-31。DnsLedger.tsx）、
// 適用除外（FR-PRT-32。ExemptionLedger.tsx）、権限（FR-PRT-33。AccessLedger.tsx）。
// Azure にあるものと、払い出しの定義を、1 行にまとめて見せる。
// ポータルは、台帳を別に持たない。Azure と定義が正で、ここではそれを並べるだけ。費用は、ホームと同じ要約を重ねる。
import { ArrowUpRight, ChevronDown, ChevronRight, Download, Search } from "lucide-react";
import { Fragment, useMemo, useState } from "react";
import { Link } from "react-router";
import {
  type Insight,
  type LedgerRow,
  type LedgerStatus,
  type Session,
  useInsights,
  useLedger,
} from "../api";
import { Badge } from "../components/Badge";
import { Tile } from "../components/Charts";
import { Empty, ErrorState, Loading } from "../components/States";
import { count, csvCell, dateName, money, percent } from "../format";
import { AccessLedger } from "./AccessLedger";
import { DnsLedger } from "./DnsLedger";
import { ExemptionLedger } from "./ExemptionLedger";
import { FirewallLedger } from "./FirewallLedger";
import { closedReason } from "./Requests";

const PLACEMENTS: Record<string, string> = {
  corp: "社内向け",
  online: "インターネット向け",
  sandbox: "試すための場所",
};

const STATUSES: Record<
  LedgerStatus,
  { label: string; tone: "ok" | "info" | "warn" | "danger" | "neutral" }
> = {
  active: { label: "使用中", tone: "ok" },
  pending: { label: "作成待ち", tone: "info" },
  removing: { label: "取り消し中", tone: "warn" },
  decommissioned: { label: "廃止", tone: "neutral" },
  disabled: { label: "無効", tone: "danger" },
};

const KINDS: Record<LedgerRow["kind"], string> = {
  "landing-zone": "払い出し",
  platform: "基盤用",
  other: "定義なし",
};

const ROLES: Record<string, string> = {
  owner: "所有者",
  contributor: "共同作成者",
  reader: "閲覧者",
};

const TERMS: Record<string, string> = { P1Y: "1 年", P3Y: "3 年", P5Y: "5 年" };

type Filter = { text: string; kind: string; placement: string; status: string };

export type LedgerView = "subscriptions" | "dns" | "firewall" | "exemptions" | "access";

const VIEWS: { key: LedgerView; to: string; label: string }[] = [
  { key: "subscriptions", to: "/ledger", label: "サブスクリプション" },
  { key: "dns", to: "/ledger/dns", label: "DNS ゾーン" },
  { key: "firewall", to: "/ledger/firewall", label: "ファイアウォール" },
  { key: "exemptions", to: "/ledger/exemptions", label: "適用除外" },
  { key: "access", to: "/ledger/access", label: "権限" },
];

/** 台帳の種類ごとの、上の説明。 */
const INTROS: Record<LedgerView, { admin: string; person: string }> = {
  subscriptions: {
    admin:
      "基盤にあるサブスクリプションの一覧です。払い出しの定義と、Azure の状態を並べています。定義はあるのに、まだ Azure にないもの（作成待ち）も出します。",
    person:
      "あなたが Azure のロールを持つサブスクリプションの一覧です。払い出しの定義と、Azure の状態を並べています。",
  },
  dns: {
    admin:
      "基盤にある Private DNS ゾーンの一覧です。基盤の共有のゾーン、申請で作ったゾーン、サービスがスポークに作ったゾーンを並べています。",
    person:
      "基盤の共有の Private DNS ゾーンと、あなたが使う払い出しのゾーン（申請で作ったもの、サービスが作ったもの）の一覧です。",
  },
  firewall: {
    admin:
      "Azure Firewall のルールの一覧です。どのスポークにも効く共通ルールと、払い出しごとに申請で足したルールを並べています。ファイアウォールのポリシーに入ったかも確かめています。",
    person:
      "どのスポークにも効く共通ルールと、あなたが使う払い出しのルールの一覧です。通したい通信が足りなければ、ここから申請できます。",
  },
  exemptions: {
    admin:
      "ポリシーの適用除外の一覧です。払い出しごとに申請で作ったものと、基盤全体のもの（MCSB）を並べています。期限と、Azure にあるかも確かめています。",
    person:
      "あなたが使う払い出しの、ポリシーの適用除外と、どの払い出しにも掛かる基盤全体の適用除外の一覧です。",
  },
  access: {
    admin:
      "Azure のロールの割り当ての一覧です。払い出しのサブスクリプションと、基盤の管理グループとサブスクリプションのものを、だれが付けたものかで分けています。",
    person:
      "あなたが Azure のロールを持つサブスクリプションで、だれがどのロールを持っているかの一覧です。",
  },
};

export function LedgerPage({
  session,
  view = "subscriptions",
}: {
  session: Session;
  view?: LedgerView;
}) {
  const admin = session.user.admin;
  return (
    <>
      <header className="entry">
        <h1 className="entry__title">台帳</h1>
        <div className="entry__body">
          <p>{admin ? INTROS[view].admin : INTROS[view].person}</p>
          <p className="entry__note">
            ここに書いてあることは、払い出しの定義（GitHub）と Azure
            から読んでいます。変えるときは、申請してください。
          </p>
        </div>
      </header>
      <nav className="tabs" aria-label="台帳の種類">
        {VIEWS.map((item) => (
          <Link key={item.key} to={item.to} aria-current={item.key === view ? "page" : undefined}>
            {item.label}
          </Link>
        ))}
      </nav>
      {view === "dns" ? (
        <DnsLedger session={session} />
      ) : view === "firewall" ? (
        <FirewallLedger session={session} />
      ) : view === "exemptions" ? (
        <ExemptionLedger session={session} />
      ) : view === "access" ? (
        <AccessLedger session={session} />
      ) : (
        <Subscriptions session={session} />
      )}
    </>
  );
}

/** サブスクリプションの台帳。 */
function Subscriptions({ session }: { session: Session }) {
  const ledger = useLedger();
  const insights = useInsights();
  const [filter, setFilter] = useState<Filter>({
    text: "",
    kind: "",
    placement: "",
    status: "",
  });
  const rows = useMemo(() => (ledger.data ?? []).filter(matches(filter)), [ledger.data, filter]);

  return (
    <>
      {ledger.isPending ? (
        <Loading label="台帳を読み込んでいます" />
      ) : ledger.isError ? (
        <ErrorState error={ledger.error} onRetry={() => ledger.refetch()} />
      ) : ledger.data.length === 0 ? (
        <Empty title="見られるサブスクリプションがありません">
          <p>サブスクリプションの Azure のロールを持つと、ここに出ます。</p>
        </Empty>
      ) : (
        <section className="entry" aria-labelledby="ledger-title">
          <h2 className="entry__title" id="ledger-title">
            サブスクリプション
          </h2>
          <Counts rows={ledger.data} />
          <Filters rows={ledger.data} filter={filter} change={setFilter} />
          <div className="ledger__tools">
            <p className="entry__note" aria-live="polite">
              {count(rows.length)} 件を表示しています（全部で {count(ledger.data.length)} 件）。
            </p>
            <button
              type="button"
              className="button button--ghost"
              disabled={rows.length === 0}
              onClick={() => save(rows, insights.data ?? {})}
            >
              <Download size={15} aria-hidden="true" /> CSV で保存
            </button>
          </div>
          {rows.length === 0 ? (
            <Empty title="当てはまるサブスクリプションがありません">
              <p>絞り込みを変えてください。</p>
            </Empty>
          ) : (
            <Table rows={rows} insights={insights.data ?? {}} session={session} />
          )}
        </section>
      )}
    </>
  );
}

/** 状態ごとの数。 */
function Counts({ rows }: { rows: LedgerRow[] }) {
  const shown = (Object.keys(STATUSES) as LedgerStatus[])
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
  rows: LedgerRow[];
  filter: Filter;
  change: (next: Filter) => void;
}) {
  const kinds = unique(rows.map((row) => row.kind));
  const placements = unique(rows.map((row) => row.placement).filter(Boolean));
  const statuses = unique(rows.map((row) => row.status));
  return (
    <div className="ledger__filters">
      <label className="field ledger__search">
        <Search className="field__icon" size={15} aria-hidden="true" />
        <span className="visually-hidden">台帳の中を探す</span>
        <input
          type="search"
          placeholder="名前、ID、責任者、チームで探す"
          value={filter.text}
          onChange={(event) => change({ ...filter, text: event.target.value })}
        />
      </label>
      <label className="ledger__choice">
        区分
        <select
          value={filter.kind}
          onChange={(event) => change({ ...filter, kind: event.target.value })}
        >
          <option value="">すべて</option>
          {kinds.map((kind) => (
            <option key={kind} value={kind}>
              {KINDS[kind]}
            </option>
          ))}
        </select>
      </label>
      <label className="ledger__choice">
        払い出し先
        <select
          value={filter.placement}
          onChange={(event) => change({ ...filter, placement: event.target.value })}
        >
          <option value="">すべて</option>
          {placements.map((placement) => (
            <option key={placement} value={placement}>
              {PLACEMENTS[placement] ?? placement}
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

function Table({
  rows,
  insights,
  session,
}: {
  rows: LedgerRow[];
  insights: Record<string, Insight>;
  session: Session;
}) {
  const [open, setOpen] = useState<string[]>([]);
  const toggle = (key: string) =>
    setOpen(open.includes(key) ? open.filter((item) => item !== key) : [...open, key]);
  return (
    <table className="plain stack ledger">
      <caption className="visually-hidden">サブスクリプションの台帳</caption>
      <thead>
        <tr>
          <th scope="col">サブスクリプション</th>
          <th scope="col">払い出し先</th>
          <th scope="col">状態</th>
          <th scope="col">責任者</th>
          <th scope="col">予算と今月の費用</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const key = keyOf(row);
          const expanded = open.includes(key);
          const more = `ledger-more-${key}`;
          return (
            <Fragment key={key}>
              <tr data-open={expanded}>
                <th scope="row" className="plain__wrap">
                  <button
                    type="button"
                    className="ledger__toggle"
                    aria-expanded={expanded}
                    aria-controls={more}
                    onClick={() => toggle(key)}
                  >
                    {expanded ? (
                      <ChevronDown size={15} aria-hidden="true" />
                    ) : (
                      <ChevronRight size={15} aria-hidden="true" />
                    )}
                    {row.display_name}
                  </button>
                  <span className="ledger__sub mono">{row.landing_zone || row.id}</span>
                </th>
                <td data-label="払い出し先">
                  {row.placement ? (PLACEMENTS[row.placement] ?? row.placement) : KINDS[row.kind]}
                  {row.misplaced && (
                    <>
                      {" "}
                      <Badge tone="warn">置き場所が違う</Badge>
                    </>
                  )}
                </td>
                <td data-label="状態">
                  <Badge tone={STATUSES[row.status].tone}>{STATUSES[row.status].label}</Badge>
                </td>
                <td data-label="責任者">{row.owner}</td>
                <td data-label="予算と今月の費用">
                  <Money row={row} insight={insights[row.id]} />
                </td>
              </tr>
              {expanded && (
                <tr className="ledger__more" id={more}>
                  <td colSpan={5}>
                    <Details row={row} insight={insights[row.id]} session={session} />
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

/** 予算は、請求の通貨で書く。通貨は、費用が読めたときに分かる。 */
function budgetName(budget: number, insight: Insight | undefined) {
  const cost = insight?.cost;
  return cost?.state === "ready" ? money(budget, cost.currency) : count(budget);
}

/** 予算と、今月のここまでの費用。費用は、読めたものだけ。 */
function Money({ row, insight }: { row: LedgerRow; insight: Insight | undefined }) {
  const cost = insight?.cost;
  const ready = cost?.state === "ready" ? cost : null;
  const budget = row.budget === null ? "" : budgetName(row.budget, insight);
  return (
    <>
      {budget && <span className="ledger__line">予算 {budget}</span>}
      {ready && (
        <span className="ledger__line">
          今月 {money(ready.total, ready.currency)}
          {row.budget ? `（${percent(ready.total / row.budget)}）` : ""}
        </span>
      )}
      {cost?.state === "pending" && <span className="ledger__line muted">費用を集計中</span>}
    </>
  );
}

function Details({
  row,
  insight,
  session,
}: {
  row: LedgerRow;
  insight: Insight | undefined;
  session: Session;
}) {
  const exists = row.id !== "" && row.status !== "pending";
  const requestable =
    closedReason(session.platform) === "" && row.landing_zone !== "" && row.can_request;
  // 項目ごとに、それを変える申請へ進む。台帳を直接は書き換えない。
  const change = (kind: string, what: string, label = "変える") =>
    requestable ? (
      <>
        {" "}
        <Link
          className="ledger__change"
          to={`/requests/new/${kind}?landing_zone=${encodeURIComponent(row.landing_zone)}`}
          aria-label={`${what}を${label}`}
        >
          {label}
        </Link>
      </>
    ) : null;
  return (
    <>
      <dl className="kv">
        <dt>区分</dt>
        <dd>{KINDS[row.kind]}</dd>
        <dt>サブスクリプション ID</dt>
        <dd className="mono">{row.id || "まだありません（作られると付きます）"}</dd>
        {row.name && (
          <>
            <dt>Azure での名前</dt>
            <dd>{row.name}</dd>
          </>
        )}
        {exists && (
          <>
            <dt>管理グループ</dt>
            <dd>
              {row.management_group || "なし"}
              {row.misplaced && <span className="ledger__line">{misplaced(row)}</span>}
            </dd>
          </>
        )}
        {row.kind === "landing-zone" && (
          <>
            <dt>表示名</dt>
            <dd>
              {row.display_name}
              {change("details", "表示名")}
            </dd>
            <dt>責任者</dt>
            <dd>
              {row.owner || "なし"}
              {change("details", "責任者")}
            </dd>
            <dt>月の予算</dt>
            <dd>
              {row.budget === null ? "なし" : budgetName(row.budget, insight)}
              {change("budget", "予算")}
            </dd>
          </>
        )}
        {row.workload && (
          <>
            <dt>種類</dt>
            <dd>{row.workload}</dd>
          </>
        )}
        {(row.kind === "landing-zone" || row.access.length > 0) && (
          <>
            <dt>使う人</dt>
            <dd>
              {row.access.length === 0 ? (
                "なし"
              ) : (
                <ul className="ledger__list">
                  {row.access.map((item) => (
                    <li key={`${item.team ?? item.application ?? item.principal_id}-${item.role}`}>
                      {item.team ? (
                        <Link to={`/teams/${item.team}`}>チーム {item.team}</Link>
                      ) : item.application ? (
                        <Link to={`/teams/${item.application.split("/")[0]}`}>
                          アプリ {item.application}
                        </Link>
                      ) : (
                        <span className="mono">{item.principal_id}</span>
                      )}
                      （{ROLES[item.role] ?? item.role}）
                    </li>
                  ))}
                </ul>
              )}
              {change("access", "使う人")}
            </dd>
          </>
        )}
        {(row.kind === "landing-zone" || row.vnets.length > 0) && (
          <>
            <dt>VNet</dt>
            <dd>
              {row.networks.length === 0 && row.vnets.length === 0 ? (
                "なし"
              ) : (
                <ul className="ledger__list">
                  {row.networks.map((item) => (
                    <li key={item.region}>
                      {item.region}、/{item.size}、サブネット {item.subnets} 個
                    </li>
                  ))}
                  {row.vnets.map((vnet) => (
                    <li key={vnet.name}>
                      <span className="mono">{vnet.name}</span>{" "}
                      <span className="mono">{vnet.prefixes.join("、")}</span>
                    </li>
                  ))}
                </ul>
              )}
              {change("network", "VNet")}
            </dd>
          </>
        )}
        {row.kind === "landing-zone" && (
          <>
            <dt>Defender のプラン</dt>
            <dd>
              {plans(row.defender_plans)}
              {change("defender", "Defender のプラン")}
            </dd>
            <dt>適用除外</dt>
            <dd>
              {row.exemptions.length === 0 ? (
                "なし"
              ) : (
                <ul className="ledger__list">
                  {row.exemptions.map((item) => (
                    <li key={item.name}>
                      <span className="mono">{item.name}</span>（
                      {item.expires ? `${dateName(item.expires)} まで` : "期限なし"}）
                    </li>
                  ))}
                </ul>
              )}
              {change("exemption", "適用除外")}
            </dd>
            <dt>Private DNS ゾーン</dt>
            <dd>
              {row.private_dns_zones.length === 0 ? (
                "なし"
              ) : (
                <ul className="ledger__list">
                  {row.private_dns_zones.map((zone) => (
                    <li key={zone} className="mono">
                      {zone}
                    </li>
                  ))}
                </ul>
              )}
              {row.placement !== "sandbox" && change("dns", "Private DNS ゾーン", "足す")}
            </dd>
            {row.placement === "corp" && (
              <>
                <dt>ファイアウォールのルール</dt>
                <dd>
                  {row.firewall_rules.length === 0 ? (
                    "なし（共通ルールだけ）"
                  ) : (
                    <ul className="ledger__list">
                      {row.firewall_rules.map((name) => (
                        <li key={name} className="mono">
                          {name}
                        </li>
                      ))}
                    </ul>
                  )}
                  {change("firewall", "ファイアウォールのルール")}{" "}
                  <Link className="ledger__change" to="/ledger/firewall">
                    台帳
                  </Link>
                </dd>
              </>
            )}
            <dt>予約</dt>
            <dd>
              {row.purchases.length === 0 ? (
                "なし"
              ) : (
                <ul className="ledger__list">
                  {row.purchases.map((item) => (
                    <li key={item.name}>
                      {item.sku} × {item.quantity}（{TERMS[item.term] ?? item.term}）
                    </li>
                  ))}
                </ul>
              )}
              {change("purchase", "予約", "買う")}
            </dd>
            <dt>承認された申請</dt>
            <dd>
              {row.requests.length === 0 ? (
                "なし"
              ) : (
                <ul className="ledger__list">
                  {[...row.requests].reverse().map((item) => (
                    <li key={item.id}>
                      {dateName(item.at)} {item.title}{" "}
                      {item.mine ? (
                        <Link to={`/requests/${item.id}`}>#{item.id}</Link>
                      ) : (
                        <span className="mono">#{item.id}</span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </dd>
          </>
        )}
      </dl>
      {row.kind === "landing-zone" && !requestable && row.status !== "pending" && (
        <p className="muted">
          {row.can_request
            ? "いまは、申請を受け付けていません。"
            : "変えるときは、所有者か共同作成者に、申請を頼みます。"}
        </p>
      )}
      <p className="entry__foot">
        {exists && <Link to={`/subscriptions/${row.id}`}>サブスクリプションの画面</Link>}
        {requestable && (
          <Link to={`/requests/new?landing_zone=${encodeURIComponent(row.landing_zone)}`}>
            ほかの申請
          </Link>
        )}
        {exists && (
          <a
            href={`https://portal.azure.com/#@/resource/subscriptions/${row.id}/overview`}
            target="_blank"
            rel="noreferrer"
          >
            Azure ポータルで開く
            <ArrowUpRight size={13} aria-hidden="true" style={{ verticalAlign: "-2px" }} />
          </a>
        )}
      </p>
    </>
  );
}

/** 使う人の相手。チーム、チームのアプリ、オブジェクト ID。 */
function accessName(item: LedgerRow["access"][number]) {
  if (item.team) return `チーム ${item.team}`;
  if (item.application) return `アプリ ${item.application}`;
  return item.principal_id ?? "";
}

/** 置き場所の違いの説明。廃止したものは、廃止用の管理グループに移る。 */
function misplaced(row: LedgerRow) {
  const wanted =
    row.status === "decommissioned"
      ? "廃止用の管理グループ"
      : `定義の払い出し先（${PLACEMENTS[row.placement] ?? row.placement}）`;
  return `${wanted}と違います。払い出しのパイプラインが動くと、移ります。`;
}

function plans(found: string[] | null) {
  if (found === null) return "全体の既定";
  return found.length === 0 ? "なし" : found.join("、");
}

function keyOf(row: LedgerRow) {
  return row.landing_zone || row.id;
}

function unique<T>(values: T[]) {
  return [...new Set(values)];
}

function matches(filter: Filter) {
  const words = filter.text.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return (row: LedgerRow) => {
    if (filter.kind && row.kind !== filter.kind) return false;
    if (filter.placement && row.placement !== filter.placement) return false;
    if (filter.status && row.status !== filter.status) return false;
    const haystack = [
      row.display_name,
      row.landing_zone,
      row.id,
      row.name,
      row.owner,
      ...row.access.map((item) => item.team ?? item.application ?? item.principal_id ?? ""),
      ...row.vnets.flatMap((vnet) => [vnet.name, ...vnet.prefixes]),
      ...row.private_dns_zones,
    ]
      .join(" ")
      .toLowerCase();
    return words.every((word) => haystack.includes(word));
  };
}

/** 表示している行を、CSV で保存する。表計算ソフトが日本語を読めるよう、先頭に BOM を付ける。 */
function save(rows: LedgerRow[], insights: Record<string, Insight>) {
  const head = [
    "表示名",
    "払い出しの名前",
    "サブスクリプション ID",
    "Azure での名前",
    "区分",
    "払い出し先",
    "管理グループ",
    "状態",
    "置き場所が違う",
    "責任者",
    "種類",
    "月の予算",
    "今月の費用",
    "月末の見込み",
    "通貨",
    "使う人",
    "VNet",
    "Defender のプラン",
    "適用除外",
    "予約",
    "Private DNS ゾーン",
    "承認された申請",
  ];
  const body = rows.map((row) => {
    const cost = insights[row.id]?.cost;
    const ready = cost?.state === "ready" ? cost : null;
    return [
      row.display_name,
      row.landing_zone,
      row.id,
      row.name,
      KINDS[row.kind],
      PLACEMENTS[row.placement] ?? row.placement,
      row.management_group,
      STATUSES[row.status].label,
      row.misplaced ? "はい" : "",
      row.owner,
      row.workload,
      row.budget ?? "",
      ready?.total ?? "",
      ready?.forecast ?? "",
      ready?.currency ?? "",
      row.access
        .map((item) => `${accessName(item)}（${ROLES[item.role] ?? item.role}）`)
        .join(" / "),
      row.vnets.map((vnet) => `${vnet.name} ${vnet.prefixes.join(" ")}`).join(" / "),
      row.kind === "landing-zone" ? plans(row.defender_plans) : "",
      row.exemptions.map((item) => `${item.name}（${item.expires || "期限なし"}）`).join(" / "),
      row.purchases.map((item) => `${item.sku} × ${item.quantity}（${item.term}）`).join(" / "),
      row.private_dns_zones.join(" / "),
      row.requests.map((item) => `#${item.id} ${item.title}`).join(" / "),
    ];
  });
  const text = [head, ...body].map((line) => line.map(csvCell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff", text], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `subscriptions-${new Date().toISOString().slice(0, 10)}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}
