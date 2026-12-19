// 台帳: ファイアウォールのルールの一覧（FR-PRT-34）。基盤の共通ルールと、払い出しごとのルール（穴あけ）を並べる。
// 共通ルールを変えられるのは基盤管理者だけ。利用者は、自分の払い出しのルールを、ここから申請に進んで変える。
import { ChevronDown, ChevronRight, Download, Search } from "lucide-react";
import { Fragment, useMemo, useState } from "react";
import { Link } from "react-router";
import {
  type FirewallRule,
  type FirewallLedger as Ledger,
  type Session,
  useFirewallLedger,
} from "../api";
import { Badge } from "../components/Badge";
import { Callout } from "../components/Callout";
import { Tile } from "../components/Charts";
import { Empty, ErrorState, Loading } from "../components/States";
import { count, csvCell } from "../format";
import { closedReason } from "./Requests";

const SCOPES: Record<FirewallRule["scope"], string> = {
  common: "共通ルール",
  landing_zone: "払い出しのルール",
};

const STATUSES: Record<
  FirewallRule["status"],
  { label: string; tone: "ok" | "info" | "warn" | "danger" | "neutral" }
> = {
  active: { label: "効いている", tone: "ok" },
  pending: { label: "反映待ち", tone: "info" },
  inactive: { label: "効いていない", tone: "neutral" },
  removing: { label: "削除待ち", tone: "warn" },
};

const DEFAULT_PORTS: Record<string, string> = { Https: "443", Http: "80" };

type Filter = { text: string; scope: string; landingZone: string; status: string };

export function FirewallLedger({ session }: { session: Session }) {
  const ledger = useFirewallLedger();
  const [filter, setFilter] = useState<Filter>({
    text: "",
    scope: "",
    landingZone: "",
    status: "",
  });
  const rules = ledger.data?.rules;
  const rows = useMemo(() => (rules ?? []).filter(matches(filter)), [rules, filter]);
  const open = closedReason(session.platform) === "";
  const settingsOpen = closedReason(session.platform, true) === "";

  if (ledger.isPending) return <Loading label="台帳を読み込んでいます" />;
  if (ledger.isError) return <ErrorState error={ledger.error} onRetry={() => ledger.refetch()} />;
  const data = ledger.data;
  const requestable = data.landing_zones.filter((item) => item.can_request);
  return (
    <section className="entry" aria-labelledby="firewall-title">
      <h2 className="entry__title" id="firewall-title">
        ファイアウォールのルール
      </h2>
      <div className="entry__body">
        <ul className="ledger__list">
          <li>
            corp のスポークから外への通信は、ハブの Azure Firewall
            を通ります。ルールに書いた通信だけを通し、ほかは通しません。
          </li>
          <li>
            共通ルール: どのスポークからも通す通信です（Windows Update
            や時刻の同期など）。変えられるのは、基盤管理者だけです。
          </li>
          <li>
            払い出しのルール: 払い出しごとに、申請で足す通信（穴あけ）です。送信元は、その払い出しの
            VNet です。外から VNet への通信（inbound）も書けます。
          </li>
        </ul>
        {!data.firewall && (
          <Callout title="この基盤には、いま Azure Firewall がありません">
            <p>
              free の構成です。ルールは定義に残り、基盤管理者が Azure Firewall
              を置く構成（production）にすると効きます。それまで、corp
              のスポークは、インターネットへの出口を持ちません。
            </p>
          </Callout>
        )}
        {session.user.admin && <Usage ledger={data} />}
        {((open && requestable.length > 0) || (settingsOpen && session.user.admin)) && (
          <p className="ledger__actions">
            {open &&
              requestable.map((item) => (
                <Link
                  key={item.landing_zone}
                  className="button"
                  to={`/requests/new/firewall?landing_zone=${encodeURIComponent(item.landing_zone)}`}
                >
                  {item.display_name} のルールを申請する
                </Link>
              ))}
            {settingsOpen && session.user.admin && (
              <Link className="button button--ghost" to="/requests/new/firewall_common">
                共通ルールを変える
              </Link>
            )}
          </p>
        )}
      </div>
      {(rules ?? []).length === 0 ? (
        <Empty title="見られるルールがありません">
          <p>共通ルールは、基盤の設定（config/settings.yaml）に書きます。</p>
        </Empty>
      ) : (
        <>
          <Counts rules={rules ?? []} />
          <Filters rules={rules ?? []} filter={filter} change={setFilter} />
          <div className="ledger__tools">
            <p className="entry__note" aria-live="polite">
              {count(rows.length)} 件を表示しています（全部で {count((rules ?? []).length)} 件）。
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
            <Empty title="当てはまるルールがありません">
              <p>絞り込みを変えてください。</p>
            </Empty>
          ) : (
            <Table rows={rows} open={open} settingsOpen={settingsOpen} />
          )}
        </>
      )}
    </section>
  );
}

/** ポリシー 1 つに置ける、払い出しのルールのまとまりの数と、使っている数（基盤管理者だけ）。 */
function Usage({ ledger }: { ledger: Ledger }) {
  const regions = Object.entries(ledger.used);
  if (regions.length === 0) return null;
  return (
    <p className="entry__note">
      払い出しのルールのまとまり（リージョンごとに {count(ledger.limit)} 件まで）:{" "}
      {regions.map(([region, used]) => `${region} ${count(used)} 件`).join("、")}
    </p>
  );
}

function Counts({ rules }: { rules: FirewallRule[] }) {
  const shown = (Object.keys(SCOPES) as FirewallRule["scope"][]).map((scope) => ({
    scope,
    number: rules.filter((rule) => rule.scope === scope).length,
  }));
  return (
    <ul className="tiles" aria-label="区分ごとの数">
      <li>
        <Tile label="全部" value={`${count(rules.length)} 件`} />
      </li>
      {shown.map(({ scope, number }) => (
        <li key={scope}>
          <Tile label={SCOPES[scope]} value={`${count(number)} 件`} />
        </li>
      ))}
    </ul>
  );
}

function Filters({
  rules,
  filter,
  change,
}: {
  rules: FirewallRule[];
  filter: Filter;
  change: (next: Filter) => void;
}) {
  const owners = [
    ...new Map(
      rules
        .filter((rule) => rule.landing_zone)
        .map((rule) => [rule.landing_zone, rule.display_name] as const),
    ),
  ];
  const statuses = [...new Set(rules.map((rule) => rule.status))];
  return (
    <div className="ledger__filters">
      <label className="field ledger__search">
        <Search className="field__icon" size={15} aria-hidden="true" />
        <span className="visually-hidden">ルールを探す</span>
        <input
          type="search"
          placeholder="ルールの名前、目的、宛先で探す"
          value={filter.text}
          onChange={(event) => change({ ...filter, text: event.target.value })}
        />
      </label>
      <label className="ledger__choice">
        区分
        <select
          value={filter.scope}
          onChange={(event) => change({ ...filter, scope: event.target.value })}
        >
          <option value="">すべて</option>
          {(Object.keys(SCOPES) as FirewallRule["scope"][]).map((scope) => (
            <option key={scope} value={scope}>
              {SCOPES[scope]}
            </option>
          ))}
        </select>
      </label>
      {owners.length > 1 && (
        <label className="ledger__choice">
          払い出し
          <select
            value={filter.landingZone}
            onChange={(event) => change({ ...filter, landingZone: event.target.value })}
          >
            <option value="">すべて</option>
            {owners.map(([name, display]) => (
              <option key={name} value={name}>
                {display}
              </option>
            ))}
          </select>
        </label>
      )}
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
  open,
  settingsOpen,
}: {
  rows: FirewallRule[];
  open: boolean;
  settingsOpen: boolean;
}) {
  const [expanded, setExpanded] = useState<string[]>([]);
  const toggle = (key: string) =>
    setExpanded(
      expanded.includes(key) ? expanded.filter((item) => item !== key) : [...expanded, key],
    );
  return (
    <table className="plain stack ledger">
      <caption className="visually-hidden">ファイアウォールのルールの台帳</caption>
      <thead>
        <tr>
          <th scope="col">ルール</th>
          <th scope="col">区分</th>
          <th scope="col">向き</th>
          <th scope="col">宛先</th>
          <th scope="col">状態</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((rule) => {
          const key = keyOf(rule);
          const shown = expanded.includes(key);
          const more = `firewall-more-${key.replaceAll(/[^a-z0-9-]/g, "-")}`;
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
                    <span className="mono">{rule.name}</span>
                  </button>
                  <span className="ledger__line">{rule.description}</span>
                </th>
                <td data-label="区分">{rule.scope === "common" ? "共通" : rule.display_name}</td>
                <td data-label="向き">{rule.direction === "inbound" ? "外から" : "外へ"}</td>
                <td data-label="宛先" className="plain__wrap">
                  <Destinations rule={rule} />
                </td>
                <td data-label="状態">
                  <Badge tone={STATUSES[rule.status].tone}>{STATUSES[rule.status].label}</Badge>
                </td>
              </tr>
              {shown && (
                <tr className="ledger__more" id={more}>
                  <td colSpan={5}>
                    <Details rule={rule} open={rule.scope === "common" ? settingsOpen : open} />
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

/** 宛先の要約。長いときは、はじめの 2 つと、残りの数。 */
function Destinations({ rule }: { rule: FirewallRule }) {
  const all = destinations(rule);
  return (
    <span className="mono">
      {all.slice(0, 2).join(", ")}
      {all.length > 2 && <span className="muted">（ほか {count(all.length - 2)} 件）</span>}
    </span>
  );
}

function Details({ rule, open }: { rule: FirewallRule; open: boolean }) {
  return (
    <>
      <dl className="kv">
        <dt>目的</dt>
        <dd>{rule.description}</dd>
        {rule.landing_zone && (
          <>
            <dt>払い出し</dt>
            <dd>
              {rule.display_name}（<span className="mono">{rule.landing_zone}</span>）
            </dd>
          </>
        )}
        <dt>向き</dt>
        <dd>{direction(rule)}</dd>
        <dt>種類</dt>
        <dd>
          {rule.type === "application"
            ? "application（宛先を名前で決め、HTTP と HTTPS を通す）"
            : "network（宛先をアドレス、サービスタグ、名前で決める）"}
        </dd>
        <dt>送信元</dt>
        <dd className="mono">{sources(rule).join(", ")}</dd>
        <dt>宛先</dt>
        <dd className="mono">{destinations(rule).join(", ")}</dd>
        <dt>プロトコルとポート</dt>
        <dd className="mono">{ports(rule)}</dd>
        <dt>リージョン</dt>
        <dd>{rule.regions.join("、")}</dd>
      </dl>
      {rule.status === "pending" && (
        <p className="muted">
          定義にはあり、ファイアウォールのポリシーにまだ入っていません。パイプラインが動くと入ります。
        </p>
      )}
      {rule.status === "removing" && (
        <p className="muted">
          払い出しを取り消しました。次に払い出しのパイプラインが動くと、ルールも消えます。
        </p>
      )}
      {open && rule.can_request && (
        <p className="entry__foot">
          {rule.scope === "common" ? (
            <Link to="/requests/new/firewall_common">共通ルールを変える</Link>
          ) : (
            <Link
              to={`/requests/new/firewall?landing_zone=${encodeURIComponent(rule.landing_zone)}`}
            >
              この払い出しのルールを変える
            </Link>
          )}
        </p>
      )}
    </>
  );
}

function direction(rule: FirewallRule) {
  return rule.direction === "inbound" ? "外から VNet へ" : "VNet から外へ";
}

/** 送信元。書いていなければ、共通ルールはすべてのスポーク、払い出しのルールはその VNet。 */
function sources(rule: FirewallRule) {
  if (rule.sources.length > 0) return rule.sources;
  if (rule.scope === "common") return [`すべてのスポーク（${rule.networks.join(", ")}）`];
  return rule.networks.length > 0
    ? [`この払い出しの VNet（${rule.networks.join(", ")}）`]
    : ["この払い出しの VNet"];
}

/** 宛先。inbound の宛先は、その払い出しの VNet。 */
function destinations(rule: FirewallRule) {
  if (rule.direction === "inbound") {
    return rule.networks.length > 0 ? rule.networks : ["この払い出しの VNet"];
  }
  return [...rule.fqdns, ...rule.fqdn_tags.map((tag) => `${tag}（タグ）`), ...rule.addresses];
}

function ports(rule: FirewallRule) {
  if (rule.type === "network") {
    return `${rule.protocols.join(", ")} / ${rule.ports.join(", ")}`;
  }
  const protocols = rule.protocols.length > 0 ? rule.protocols : ["Https"];
  return protocols
    .map(
      (protocol) =>
        `${protocol} ${(rule.ports.length > 0 ? rule.ports : [DEFAULT_PORTS[protocol]]).join(", ")}`,
    )
    .join(" / ");
}

function keyOf(rule: FirewallRule) {
  return `${rule.scope}/${rule.landing_zone}/${rule.name}`;
}

function matches(filter: Filter) {
  const words = filter.text.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return (rule: FirewallRule) => {
    if (filter.scope && rule.scope !== filter.scope) return false;
    if (filter.landingZone && rule.landing_zone !== filter.landingZone) return false;
    if (filter.status && rule.status !== filter.status) return false;
    const haystack = [
      rule.name,
      rule.description,
      rule.landing_zone,
      rule.display_name,
      ...rule.sources,
      ...destinations(rule),
    ]
      .join(" ")
      .toLowerCase();
    return words.every((word) => haystack.includes(word));
  };
}

/** 表示している行を、CSV で保存する。表計算ソフトが日本語を読めるよう、先頭に BOM を付ける。 */
function save(rows: FirewallRule[]) {
  const head = [
    "ルール",
    "目的",
    "区分",
    "払い出し",
    "種類",
    "向き",
    "送信元",
    "宛先",
    "プロトコルとポート",
    "リージョン",
    "状態",
  ];
  const body = rows.map((rule) => [
    rule.name,
    rule.description,
    SCOPES[rule.scope],
    rule.landing_zone,
    rule.type,
    direction(rule),
    sources(rule).join(" / "),
    destinations(rule).join(" / "),
    ports(rule),
    rule.regions.join(" / "),
    STATUSES[rule.status].label,
  ]);
  const text = [head, ...body].map((line) => line.map(csvCell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff", text], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `firewall-rules-${new Date().toISOString().slice(0, 10)}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}
