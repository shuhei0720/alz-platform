// 台帳: Private DNS ゾーンの一覧（FR-PRT-31）。基盤の共有のゾーン、申請で作ったゾーン（カスタム）、
// サービスがスポークに作ったゾーンを並べる。ゾーンを足すときは、申請に進む。レコードは、利用者が Azure で登録する。
import { ArrowUpRight, ChevronDown, ChevronRight, Download, Search } from "lucide-react";
import { Fragment, useMemo, useState } from "react";
import { Link } from "react-router";
import { type DnsCategory, type DnsZone, type Session, useDnsLedger } from "../api";
import { Badge } from "../components/Badge";
import { Tile } from "../components/Charts";
import { Empty, ErrorState, Loading } from "../components/States";
import { count, csvCell } from "../format";
import { closedReason } from "./Requests";

const CATEGORIES: Record<DnsCategory, string> = {
  custom: "申請で作ったもの",
  service: "サービスが作ったもの",
  shared: "基盤の共有",
  other: "その他",
};

const STATUSES: Record<
  DnsZone["status"],
  { label: string; tone: "ok" | "info" | "warn" | "danger" | "neutral" }
> = {
  active: { label: "使用中", tone: "ok" },
  pending: { label: "作成待ち", tone: "info" },
  removing: { label: "削除待ち", tone: "warn" },
};

type Filter = { text: string; category: string; status: string };

export function DnsLedger({ session }: { session: Session }) {
  const ledger = useDnsLedger();
  const [filter, setFilter] = useState<Filter>({ text: "", category: "", status: "" });
  const zones = ledger.data?.zones;
  const rows = useMemo(() => (zones ?? []).filter(matches(filter)), [zones, filter]);
  const open = closedReason(session.platform) === "";

  if (ledger.isPending) return <Loading label="台帳を読み込んでいます" />;
  if (ledger.isError) return <ErrorState error={ledger.error} onRetry={() => ledger.refetch()} />;
  const { suffixes, regions } = ledger.data;
  return (
    <section className="entry" aria-labelledby="dns-title">
      <h2 className="entry__title" id="dns-title">
        Private DNS ゾーン
      </h2>
      <div className="entry__body">
        <ul className="ledger__list">
          <li>
            基盤の共有: Private Endpoint
            の名前を登録するゾーンです。登録は、基盤のポリシーが自動で行います。
          </li>
          <li>
            申請で作ったもの: 社内だけで使う名前のゾーンです。基盤が持ち、すべてのハブと、払い出しの
            VNet にリンクします。所有者と共同作成者は、Azure ポータルか Azure CLI
            で、レコードを自由に登録できます。
            {suffixes.length > 0
              ? `名前は、${suffixes.join("、")} のどれかの下にします。`
              : "この基盤では、名前の末尾が決まっていないので、作れません。"}
            ほかのゾーンと同じ名前や、重なる名前は申請できません。
          </li>
          <li>
            サービスが作ったもの: AKS や PostgreSQL
            などが、スポークに自分で作るゾーンです。ハブへのリンクは、基盤のポリシーが自動で作ります。ほかの名前のゾーンは、スポークには作れません。
          </li>
        </ul>
        {open && suffixes.length > 0 && (
          <p>
            <Link className="button" to="/requests/new/dns">
              Private DNS ゾーンを申請する
            </Link>
          </p>
        )}
      </div>
      {(zones ?? []).length === 0 ? (
        <Empty title="見られる Private DNS ゾーンがありません">
          <p>基盤をデプロイすると、共有のゾーンが出ます。</p>
        </Empty>
      ) : (
        <>
          <Counts zones={zones ?? []} />
          <Filters zones={zones ?? []} filter={filter} change={setFilter} />
          <div className="ledger__tools">
            <p className="entry__note" aria-live="polite">
              {count(rows.length)} 件を表示しています（全部で {count((zones ?? []).length)} 件）。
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
            <Empty title="当てはまるゾーンがありません">
              <p>絞り込みを変えてください。</p>
            </Empty>
          ) : (
            <Table rows={rows} regions={regions} open={open} />
          )}
        </>
      )}
    </section>
  );
}

/** 区分ごとの数。 */
function Counts({ zones }: { zones: DnsZone[] }) {
  const shown = (Object.keys(CATEGORIES) as DnsCategory[])
    .map((category) => ({
      category,
      number: zones.filter((zone) => zone.category === category).length,
    }))
    .filter((item) => item.number > 0);
  return (
    <ul className="tiles" aria-label="区分ごとの数">
      <li>
        <Tile label="全部" value={`${count(zones.length)} 件`} />
      </li>
      {shown.map(({ category, number }) => (
        <li key={category}>
          <Tile label={CATEGORIES[category]} value={`${count(number)} 件`} />
        </li>
      ))}
    </ul>
  );
}

function Filters({
  zones,
  filter,
  change,
}: {
  zones: DnsZone[];
  filter: Filter;
  change: (next: Filter) => void;
}) {
  const categories = [...new Set(zones.map((zone) => zone.category))];
  const statuses = [...new Set(zones.map((zone) => zone.status))];
  return (
    <div className="ledger__filters">
      <label className="field ledger__search">
        <Search className="field__icon" size={15} aria-hidden="true" />
        <span className="visually-hidden">ゾーンを探す</span>
        <input
          type="search"
          placeholder="ゾーンの名前、払い出し、VNet で探す"
          value={filter.text}
          onChange={(event) => change({ ...filter, text: event.target.value })}
        />
      </label>
      <label className="ledger__choice">
        区分
        <select
          value={filter.category}
          onChange={(event) => change({ ...filter, category: event.target.value })}
        >
          <option value="">すべて</option>
          {categories.map((category) => (
            <option key={category} value={category}>
              {CATEGORIES[category]}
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

function Table({ rows, regions, open }: { rows: DnsZone[]; regions: string[]; open: boolean }) {
  const [expanded, setExpanded] = useState<string[]>([]);
  const toggle = (key: string) =>
    setExpanded(
      expanded.includes(key) ? expanded.filter((item) => item !== key) : [...expanded, key],
    );
  return (
    <table className="plain stack ledger">
      <caption className="visually-hidden">Private DNS ゾーンの台帳</caption>
      <thead>
        <tr>
          <th scope="col">ゾーン</th>
          <th scope="col">区分</th>
          <th scope="col">払い出し</th>
          <th scope="col">状態</th>
          <th scope="col">ハブへのリンク</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((zone) => {
          const key = keyOf(zone);
          const shown = expanded.includes(key);
          const more = `dns-more-${key.replaceAll(/[^a-z0-9-]/g, "-")}`;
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
                    <span className="mono">{zone.name}</span>
                  </button>
                </th>
                <td data-label="区分">{CATEGORIES[zone.category]}</td>
                <td data-label="払い出し">{zone.display_name || zone.landing_zone || "なし"}</td>
                <td data-label="状態">
                  <Badge tone={STATUSES[zone.status].tone}>{STATUSES[zone.status].label}</Badge>
                </td>
                <td data-label="ハブへのリンク">
                  <Hubs zone={zone} regions={regions} />
                </td>
              </tr>
              {shown && (
                <tr className="ledger__more" id={more}>
                  <td colSpan={5}>
                    <Details zone={zone} open={open} />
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

/** ハブへのリンク。確かめるのは、カスタムとサービスが作ったものだけ。 */
function Hubs({ zone, regions }: { zone: DnsZone; regions: string[] }) {
  if (zone.category !== "custom" && zone.category !== "service") {
    return <span className="muted">対象外</span>;
  }
  if (zone.status === "pending") return <span className="muted">作られると、リンクします</span>;
  if (zone.missing_hubs.length === 0) return <Badge tone="ok">すべてのハブ</Badge>;
  const linked = regions.length - zone.missing_hubs.length;
  return (
    <>
      <Badge tone="warn">{linked === 0 ? "なし" : "一部"}</Badge>
      <span className="ledger__line">足りない: {zone.missing_hubs.join("、")}</span>
    </>
  );
}

function Details({ zone, open }: { zone: DnsZone; open: boolean }) {
  const group = zone.id.split("/")[4] ?? "";
  return (
    <>
      <dl className="kv">
        <dt>区分</dt>
        <dd>{CATEGORIES[zone.category]}</dd>
        {zone.landing_zone && (
          <>
            <dt>払い出し</dt>
            <dd>
              {zone.display_name}（<span className="mono">{zone.landing_zone}</span>）
            </dd>
          </>
        )}
        <dt>サブスクリプション ID</dt>
        <dd className="mono">{zone.subscription_id}</dd>
        <dt>リソースグループ</dt>
        <dd className="mono">{group || "作られると決まります"}</dd>
        <dt>レコード</dt>
        <dd>
          {zone.records === null
            ? "作られると、登録できます"
            : `${count(zone.records)} 件（SOA を除く）`}
        </dd>
        <dt>リンク</dt>
        <dd>
          {zone.links.length === 0 && zone.other_links === 0 ? (
            "なし"
          ) : (
            <ul className="ledger__list">
              {zone.links.map((link) => (
                <li key={link.name}>
                  <span className="mono">{link.network}</span>
                  {link.hub && `（${link.hub} のハブ）`}
                </li>
              ))}
              {zone.other_links > 0 && (
                <li className="muted">ほかの払い出しの VNet {count(zone.other_links)} 件</li>
              )}
            </ul>
          )}
        </dd>
      </dl>
      {zone.status === "removing" && (
        <p className="muted">
          払い出しの定義から外したゾーンです。次に払い出しのパイプラインが動くと、レコードとともに消えます。
        </p>
      )}
      <p className="entry__foot">
        {zone.id && (
          <a
            href={`https://portal.azure.com/#@/resource${zone.id}/overview`}
            target="_blank"
            rel="noreferrer"
          >
            Azure ポータルで開く
            <ArrowUpRight size={13} aria-hidden="true" style={{ verticalAlign: "-2px" }} />
          </a>
        )}
        {open && zone.can_request && (
          <Link to={`/requests/new/dns?landing_zone=${encodeURIComponent(zone.landing_zone)}`}>
            この払い出しにゾーンを足す
          </Link>
        )}
      </p>
    </>
  );
}

function keyOf(zone: DnsZone) {
  return zone.id || `${zone.landing_zone}/${zone.name}`;
}

function matches(filter: Filter) {
  const words = filter.text.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return (zone: DnsZone) => {
    if (filter.category && zone.category !== filter.category) return false;
    if (filter.status && zone.status !== filter.status) return false;
    const haystack = [
      zone.name,
      zone.landing_zone,
      zone.display_name,
      ...zone.links.map((link) => link.network),
    ]
      .join(" ")
      .toLowerCase();
    return words.every((word) => haystack.includes(word));
  };
}

/** 表示している行を、CSV で保存する。表計算ソフトが日本語を読めるよう、先頭に BOM を付ける。 */
function save(rows: DnsZone[]) {
  const head = [
    "ゾーン",
    "区分",
    "払い出し",
    "状態",
    "サブスクリプション ID",
    "レコード",
    "リンク",
    "リンクのないハブ",
  ];
  const body = rows.map((zone) => [
    zone.name,
    CATEGORIES[zone.category],
    zone.landing_zone,
    STATUSES[zone.status].label,
    zone.subscription_id,
    zone.records ?? "",
    zone.links.map((link) => link.network).join(" / "),
    zone.missing_hubs.join(" / "),
  ]);
  const text = [head, ...body].map((line) => line.map(csvCell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob(["\ufeff", text], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `private-dns-zones-${new Date().toISOString().slice(0, 10)}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}
