// 構成図。Azure にあるものを、設定と、パイプラインの実行状況に重ねて見せる
// （docs/design/DES-007-portal.md の 9.1）。
// どの要素が、どの要素の中にあるかは、API が決める。ここは、それを入れ子の箱として描くだけ。
// 箱は、幅に合わせて折り返す。幅の狭い画面では、縦に積まれる。

import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowUpRight,
  Boxes,
  Box as BoxIcon,
  BrickWall,
  Check,
  CircleDashed,
  Diff,
  FolderTree,
  Globe,
  KeyRound,
  Layers,
  Link2,
  List as ListIcon,
  LoaderCircle,
  type LucideIcon,
  MapPin,
  Maximize2,
  Minimize2,
  Network,
  Package,
  Router,
  ScrollText,
  Search,
  ShieldCheck,
  ShieldHalf,
  Signpost,
  SquareTerminal,
  Trash2,
  Unlink2,
  Waypoints,
  Workflow,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { Fragment, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import {
  type DiagramElement,
  type DiagramNode,
  type DiagramView,
  type ElementState,
  type Insight,
  type Session,
  useDiagram,
  useInsights,
} from "../api";
import { Badge } from "../components/Badge";
import { Callout } from "../components/Callout";
import { ErrorState, Loading } from "../components/States";
import { money } from "../format";
import { STACKS } from "../stacks";
import { when } from "./Requests";

type Known = Exclude<ElementState, "">;

// 状態。重いものから並べる。色だけに頼らず、記号と文字を必ず出す。
const STATES: Record<
  Known,
  { label: string; tone: "neutral" | "ok" | "warn" | "danger" | "info"; icon: LucideIcon }
> = {
  destroying: { label: "削除中", tone: "warn", icon: Trash2 },
  deploying: { label: "デプロイ中", tone: "info", icon: LoaderCircle },
  failed: { label: "失敗", tone: "danger", icon: X },
  drifted: { label: "差分あり", tone: "warn", icon: Diff },
  ok: { label: "正常", tone: "ok", icon: Check },
  missing: { label: "未デプロイ", tone: "neutral", icon: CircleDashed },
};
const ORDER = Object.keys(STATES) as Known[];

// 要素の種類の、呼び方と絵。
const KINDS: Record<string, { label: string; icon: LucideIcon }> = {
  "management-group": { label: "管理グループ", icon: FolderTree },
  subscription: { label: "サブスクリプション", icon: KeyRound },
  hub: { label: "ハブ VNet", icon: Waypoints },
  spoke: { label: "スポーク VNet", icon: Network },
  "network-manager": { label: "Virtual Network Manager", icon: Workflow },
  dns: { label: "Private DNS", icon: Globe },
  workspace: { label: "Log Analytics", icon: ScrollText },
  policy: { label: "Azure Policy", icon: ShieldCheck },
  region: { label: "リージョン", icon: MapPin },
  shared: { label: "リージョンによらないもの", icon: Boxes },
  firewall: { label: "Azure Firewall", icon: BrickWall },
  gateway: { label: "仮想ネットワーク ゲートウェイ", icon: Router },
  bastion: { label: "Azure Bastion", icon: SquareTerminal },
  resolver: { label: "DNS Private Resolver", icon: Signpost },
  ddos: { label: "DDoS Protection", icon: ShieldHalf },
  stack: { label: "スタック", icon: Layers },
  "landing-zone": { label: "払い出し", icon: Package },
};

// ハブとスポークの、つながり方。
const LINKS = {
  connected: { label: "ハブと接続済み", icon: Link2 },
  pending: { label: "ハブとの接続待ち", icon: Unlink2 },
};

const ZOOMS = [0.5, 0.65, 0.8, 1, 1.25, 1.5];
const CLOCK = new Intl.DateTimeFormat("ja-JP", { timeStyle: "medium" });

type Tree = { element: DiagramElement; link: DiagramNode["link"]; children: Tree[] };

/** 切り口の中の要素を、入れ子に組む。 */
function grow(view: DiagramView, elements: Map<string, DiagramElement>): Tree[] {
  const trees = new Map<string, Tree>();
  for (const node of view.nodes) {
    const element = elements.get(node.id);
    if (element) trees.set(node.id, { element, link: node.link, children: [] });
  }
  const top: Tree[] = [];
  for (const node of view.nodes) {
    const tree = trees.get(node.id);
    if (tree) (trees.get(node.parent)?.children ?? top).push(tree);
  }
  return top;
}

function nameOf(element: DiagramElement) {
  return element.kind === "stack" ? (STACKS[element.name] ?? element.name) : element.name;
}

function kindOf(element: DiagramElement) {
  return KINDS[element.kind] ?? { label: "", icon: BoxIcon };
}

/** 探す言葉が、この要素のどこかにあるか。 */
function mentions(element: DiagramElement, text: string) {
  const words = [nameOf(element), element.name, element.detail, kindOf(element).label];
  const all = [...words, ...element.facts.map(([, value]) => value)].join("\n").toLowerCase();
  return all.includes(text.trim().toLowerCase());
}

export function Diagram({ session }: { session: Session }) {
  const diagram = useDiagram();
  const client = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [text, setText] = useState("");
  const [wanted, setWanted] = useState<Known[]>([]);
  const [selected, setSelected] = useState("");
  const [zoom, setZoom] = useState(3);
  const [large, setLarge] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    if (large) dialog.current?.showModal();
  }, [large]);

  // 動いていたものが終わったら、基盤の状態（枠が持っている）と、サブスクリプションを読み直す。
  const active = diagram.data?.active ?? false;
  const wasActive = useRef(false);
  useEffect(() => {
    if (wasActive.current && !active) {
      client.invalidateQueries({ queryKey: ["session"] });
      client.invalidateQueries({ queryKey: ["subscriptions"] });
    }
    wasActive.current = active;
  }, [active, client]);

  const title = (
    <header className="entry">
      <h1 className="entry__title">構成図</h1>
      <p className="entry__note">
        Azure にあるものを読んで、そのまま描いています
        {diagram.dataUpdatedAt > 0 && (
          <>
            {" "}
            ── 最後に読んだのは{" "}
            <time dateTime={new Date(diagram.dataUpdatedAt).toISOString()}>
              {CLOCK.format(diagram.dataUpdatedAt)}
            </time>
          </>
        )}
      </p>
    </header>
  );

  if (!diagram.data) {
    return (
      <>
        {title}
        {diagram.isPending ? (
          <Loading label="構成図を読み込んでいます" />
        ) : (
          <ErrorState error={diagram.error} onRetry={() => diagram.refetch()} />
        )}
      </>
    );
  }

  const { data } = diagram;
  const elements = new Map(data.elements.map((element) => [element.id, element]));
  const view = data.views.find((found) => found.key === params.get("view")) ?? data.views[0];
  if (!view) return title;
  const listed = params.get("show") === "list";
  const shown = view.nodes.flatMap((node) => elements.get(node.id) ?? []);
  const parents = new Map(view.nodes.map((node) => [node.id, elements.get(node.parent)]));
  const filtering = text.trim() !== "" || wanted.length > 0;
  const matches = (element: DiagramElement) =>
    (wanted.length === 0 || wanted.some((state) => state === element.state)) &&
    mentions(element, text);
  const hits = shown.filter(matches);
  const chosen = elements.get(selected);

  /** いまの絞り込みを残したまま、切り口や見せ方を変える行き先。 */
  const to = (change: Record<string, string>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(change)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    return `?${next}`;
  };
  const toggle = (state: Known) =>
    setWanted(wanted.includes(state) ? wanted.filter((one) => one !== state) : [...wanted, state]);
  const context: Context = {
    selected,
    select: (id) => setSelected(id === selected ? "" : id),
    filtering,
    matches,
  };

  const frame = (
    <div className="dg-frame">
      <nav className="tabs" aria-label="切り口">
        {data.views.map((found) => (
          <Link
            key={found.key}
            to={to({ view: found.key })}
            replace
            aria-current={found.key === view.key ? "page" : undefined}
          >
            {found.title}
          </Link>
        ))}
      </nav>

      <div className="dg-tools">
        <label className="field dg-tools__search">
          <Search className="field__icon" size={15} aria-hidden="true" />
          <span className="visually-hidden">構成図の中を探す</span>
          <input
            type="search"
            placeholder="名前やアドレスで探す"
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        <div className="dg-tools__buttons">
          {!listed && (
            <>
              <button
                type="button"
                className="button button--ghost button--icon"
                aria-label="縮小"
                title="縮小"
                disabled={zoom === 0}
                onClick={() => setZoom(zoom - 1)}
              >
                <ZoomOut size={16} aria-hidden="true" />
              </button>
              <button
                type="button"
                className="button button--ghost dg-tools__zoom"
                aria-label={`いまの大きさは ${Math.round((ZOOMS[zoom] ?? 1) * 100)}%。元の大きさに戻す`}
                title="元の大きさに戻す"
                onClick={() => setZoom(3)}
              >
                {Math.round((ZOOMS[zoom] ?? 1) * 100)}%
              </button>
              <button
                type="button"
                className="button button--ghost button--icon"
                aria-label="拡大"
                title="拡大"
                disabled={zoom === ZOOMS.length - 1}
                onClick={() => setZoom(zoom + 1)}
              >
                <ZoomIn size={16} aria-hidden="true" />
              </button>
            </>
          )}
          <button
            type="button"
            className="button button--ghost"
            onClick={() => setParams(to({ show: listed ? "" : "list" }), { replace: true })}
          >
            {listed ? (
              <Boxes size={16} aria-hidden="true" />
            ) : (
              <ListIcon size={16} aria-hidden="true" />
            )}
            {listed ? "図で見る" : "一覧で見る"}
          </button>
          <button
            type="button"
            className="button button--ghost"
            onClick={() => (large ? dialog.current?.close() : setLarge(true))}
          >
            {large ? (
              <Minimize2 size={16} aria-hidden="true" />
            ) : (
              <Maximize2 size={16} aria-hidden="true" />
            )}
            {large ? "元の画面に戻る" : "大きく表示"}
          </button>
        </div>
      </div>

      {/* biome-ignore lint/a11y/useSemanticElements: ボタンをまとめるだけで、入力欄の組ではない */}
      <div className="dg-chips" role="group" aria-label="状態で絞り込む">
        {ORDER.map((state) => {
          const { label, icon: Icon } = STATES[state];
          const count = shown.filter((element) => element.state === state).length;
          return (
            <button
              key={state}
              type="button"
              className="dg-chip"
              data-state={state}
              aria-pressed={wanted.includes(state)}
              disabled={count === 0 && !wanted.includes(state)}
              onClick={() => toggle(state)}
            >
              <Icon size={13} aria-hidden="true" />
              {label} <span className="dg-chip__count">{count}</span>
            </button>
          );
        })}
        {filtering && (
          <button
            type="button"
            className="button button--ghost dg-chips__clear"
            onClick={() => {
              setText("");
              setWanted([]);
            }}
          >
            絞り込みをやめる
          </button>
        )}
      </div>
      <p className="dg-hits" role="status">
        {filtering && `${shown.length} 個のうち、${hits.length} 個が当てはまります。`}
        {data.active && "パイプラインが動いています。動いている間は、数秒おきに読み直します。"}
      </p>

      {listed ? (
        <Rows
          title={view.title}
          rows={filtering ? hits : shown}
          parents={parents}
          context={context}
        />
      ) : (
        // biome-ignore lint/a11y/noNoninteractiveTabindex: はみ出した図を、キーボードでも動かせるようにする
        <section className="dg-canvas" aria-label={`${view.title}の図`} tabIndex={0}>
          <ul className="dg" style={{ zoom: ZOOMS[zoom] }}>
            {grow(view, elements).map((tree) => (
              <Box key={tree.element.id} tree={tree} context={context} />
            ))}
          </ul>
        </section>
      )}

      {chosen && (
        <Sheet element={chosen} admin={session.user.admin} close={() => setSelected("")} />
      )}
    </div>
  );

  return (
    <>
      {title}
      {!session.platform.deployed && !data.active && (
        <Callout title="基盤は、まだデプロイされていません">
          <p>設定にあるものを「未デプロイ」として描いています。</p>
        </Callout>
      )}
      {!data.pipeline && (
        <Callout title="パイプラインの実行状況を読めません">
          <p>状態は、Azure にあるかどうかだけで出しています。</p>
        </Callout>
      )}
      {diagram.isRefetchError && (
        <Callout tone="warn" title="最新の状態を読めませんでした">
          <p>最後に読めたときの図を出しています。</p>
        </Callout>
      )}
      {large ? (
        <dialog
          ref={dialog}
          className="dg-dialog"
          aria-label="構成図"
          onClose={() => setLarge(false)}
        >
          {frame}
        </dialog>
      ) : (
        frame
      )}
    </>
  );
}

type Context = {
  selected: string;
  select: (id: string) => void;
  /** 探す言葉か、状態で、絞り込んでいるか。 */
  filtering: boolean;
  matches: (element: DiagramElement) => boolean;
};

function StateBadge({ state }: { state: Known }) {
  const { label, tone, icon } = STATES[state];
  return (
    <Badge tone={tone} icon={icon}>
      {label}
    </Badge>
  );
}

/** 要素 1 つ。中に要素があれば、それを囲む箱になる。 */
function Box({ tree, context }: { tree: Tree; context: Context }) {
  const { element, link, children } = tree;
  const { label, icon: Icon } = kindOf(element);
  const hit = context.filtering && context.matches(element);
  const state = element.state ? STATES[element.state] : null;
  const tie = link ? LINKS[link] : null;
  return (
    <li
      className={children.length > 0 ? "dg__node dg__node--group" : "dg__node"}
      data-state={element.state || undefined}
      data-dim={context.filtering && !hit ? "" : undefined}
      data-hit={hit ? "" : undefined}
    >
      <button
        type="button"
        className="dg__head"
        aria-pressed={context.selected === element.id}
        onClick={() => context.select(element.id)}
      >
        <Icon className="dg__icon" size={18} aria-hidden="true" />
        <span className="dg__text">
          {label && <span className="dg__kind">{label} </span>}
          <span className="dg__name">{nameOf(element)} </span>
          {element.detail && <span className="dg__detail">{element.detail} </span>}
        </span>
        {tie && (
          <span className="dg__tag" data-link={link}>
            <tie.icon size={12} aria-hidden="true" />
            {tie.label}{" "}
          </span>
        )}
        {state && (
          <span className="dg__tag" data-state={element.state}>
            <state.icon size={12} aria-hidden="true" />
            {state.label}
          </span>
        )}
      </button>
      {children.length > 0 && (
        <ul className="dg__children">
          {children.map((child) => (
            <Box key={child.element.id} tree={child} context={context} />
          ))}
        </ul>
      )}
    </li>
  );
}

/** 図と同じ内容の一覧表。 */
function Rows({
  title,
  rows,
  parents,
  context,
}: {
  title: string;
  rows: DiagramElement[];
  parents: Map<string, DiagramElement | undefined>;
  context: Context;
}) {
  return (
    <table className="plain stack" aria-label={`${title}の一覧`}>
      <thead>
        <tr>
          <th scope="col">名前</th>
          <th scope="col">種類</th>
          <th scope="col">状態</th>
          <th scope="col">どこにあるか</th>
          <th scope="col">補足</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((element) => {
          const parent = parents.get(element.id);
          return (
            <tr key={element.id}>
              <th scope="row" className="plain__wrap">
                <button
                  type="button"
                  className="dg-row"
                  aria-pressed={context.selected === element.id}
                  onClick={() => context.select(element.id)}
                >
                  {nameOf(element)}
                </button>
              </th>
              <td data-label="種類">{kindOf(element).label}</td>
              <td data-label="状態">{element.state && <StateBadge state={element.state} />}</td>
              <td data-label="どこにあるか">{parent && nameOf(parent)}</td>
              <td data-label="補足">{element.detail}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** 選んだ要素の情報。図を動かしても、画面の下に残る。 */
/** サブスクリプションの、費用、スコア、件数。 */
function Numbers({ insight }: { insight: Insight }) {
  const { cost } = insight;
  return (
    <>
      <dt>今月の費用</dt>
      <dd>
        {cost.state === "ready"
          ? `${money(cost.total, cost.currency)}（月末の見込み ${money(cost.forecast, cost.currency)}）`
          : cost.state === "pending"
            ? "集計中"
            : "読めませんでした"}
      </dd>
      <dt>セキュアスコア</dt>
      <dd>{insight.score === null ? "まだ採点されていません" : `${insight.score}%`}</dd>
      <dt>ポリシーの非準拠</dt>
      <dd>{insight.noncompliant} 件</dd>
      <dt>推奨事項</dt>
      <dd>
        {insight.advisor} 件
        {insight.high > 0 && `（ほかに、重大度「高」のセキュリティの推奨事項 ${insight.high} 件）`}
      </dd>
    </>
  );
}

function Sheet({
  element,
  admin,
  close,
}: {
  element: DiagramElement;
  admin: boolean;
  close: () => void;
}) {
  const stack = element.stack && (STACKS[element.stack] ?? element.stack);
  // サブスクリプションなら、費用、スコア、件数も出す（見られるものだけ。基盤がない間は、ない）。
  const subscription = /^\/subscriptions\/([^/]+)$/.exec(element.id)?.[1] ?? "";
  const insight = useInsights().data?.[subscription];
  return (
    <section className="dg-sheet" aria-label="選んだ要素" aria-live="polite">
      <div className="dg-sheet__head">
        <p className="dg-sheet__kind">{kindOf(element).label}</p>
        <h2 className="dg-sheet__title">{nameOf(element)}</h2>
        {element.state && <StateBadge state={element.state} />}
        <button
          type="button"
          className="button button--ghost button--icon dg-sheet__close"
          aria-label="閉じる"
          title="閉じる"
          onClick={close}
        >
          <X size={16} aria-hidden="true" />
        </button>
      </div>
      {element.reason && (
        <p className="dg-sheet__reason">
          {element.reason}
          {element.since && <>（もとになった実行が始まったのは {when(element.since)}）</>}
        </p>
      )}
      <dl className="kv">
        {stack && element.kind !== "stack" && (
          <>
            <dt>作るスタック</dt>
            <dd>{stack}</dd>
          </>
        )}
        {element.facts.map(([label, value]) => (
          <Fragment key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </Fragment>
        ))}
        {insight && <Numbers insight={insight} />}
      </dl>
      <p className="dg-sheet__links">
        {insight && <Link to={`/subscriptions/${subscription}`}>費用と準拠をくわしく見る</Link>}
        {insight && element.landing_zone && (
          <Link to={`/consult?agent=inquiry&subscription=${subscription}`}>
            このサブスクリプションについて相談する
          </Link>
        )}
        {element.landing_zone && (
          <Link to={`/requests/new?landing_zone=${encodeURIComponent(element.landing_zone)}`}>
            このサブスクリプションについて申請する
          </Link>
        )}
        {admin && element.kind === "stack" && <Link to="/admin">デプロイと削除の画面へ</Link>}
        {element.url && (
          <a href={element.url} target="_blank" rel="noreferrer">
            もとになった実行を GitHub で見る
            <ArrowUpRight size={13} aria-hidden="true" />
          </a>
        )}
      </p>
    </section>
  );
}
