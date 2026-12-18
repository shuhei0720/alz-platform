// 費用のタブ。この月の費用、前月や予算との比較、日ごとの推移、内訳。
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { type CostRow, type CostView, type Subscription, useCosts } from "../api";
import { Callout } from "../components/Callout";
import { type Bar, BudgetMeter, Columns, Ranked, Tile } from "../components/Charts";
import { ErrorState, Loading } from "../components/States";
import { change, dayName, money, monthName, percent, resourceName } from "../format";
import { when } from "./Requests";

type Ready = Extract<CostView, { state: "ready" }>;

const DIMENSIONS = [
  { key: "service", label: "サービス" },
  { key: "resource_group", label: "リソースグループ" },
  { key: "resource", label: "リソース" },
  { key: "tag", label: "タグ" },
] as const;
type Dimension = (typeof DIMENSIONS)[number]["key"];

export function SubscriptionCosts({ subscription }: { subscription: Subscription }) {
  const [params, setParams] = useSearchParams();
  const [dimension, setDimension] = useState<Dimension>("service");
  const costs = useCosts(subscription.id, params.get("month") ?? "", params.get("tag") ?? "");

  if (costs.isPending) return <Loading label="費用を読み込んでいます" />;
  if (costs.isError) return <ErrorState error={costs.error} onRetry={() => costs.refetch()} />;
  const view = costs.data;
  if (view.state !== "ready") return <CostNotReady state={view.state} />;

  /** 月やタグを替える。ほかの指定（タブなど）は、残す。 */
  const choose = (key: "month" | "tag", value: string) =>
    setParams(
      (before) => {
        const next = new URLSearchParams(before);
        next.set(key, value);
        return next;
      },
      { replace: true },
    );
  const current = view.month === view.months[0];
  return (
    <section className="entry" aria-labelledby="costs-title">
      <h2 className="entry__title" id="costs-title">
        {monthName(view.month)}の費用
      </h2>
      <p className="entry__note">
        Azure の費用のデータは、使ってから反映まで 1 日ほどかかります。最後に読んだのは{" "}
        {when(view.as_of)}。
      </p>
      {/* 月やタグを替えて読み直している間は、前の表示を薄くして残す。 */}
      <div className="entry__body" data-stale={costs.isPlaceholderData || undefined}>
        <Months
          months={view.months}
          month={view.month}
          choose={(month) => choose("month", month)}
        />
        <Figures view={view} current={current} />
        <Daily view={view} current={current} />

        <figure className="figure">
          <figcaption className="figure__head">
            <span className="figure__title">内訳</span>
            <fieldset className="segmented">
              <legend className="visually-hidden">内訳の分け方</legend>
              {DIMENSIONS.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  aria-pressed={item.key === dimension}
                  onClick={() => {
                    setDimension(item.key);
                    // タグ別は、タグの名前を選んでから出す。はじめは、1 つ目の名前。
                    if (item.key === "tag" && !view.tag && view.tag_keys[0]) {
                      choose("tag", view.tag_keys[0]);
                    }
                  }}
                >
                  {item.label}
                </button>
              ))}
            </fieldset>
          </figcaption>
          {dimension === "tag" && view.tag_keys.length > 0 && (
            <label className="figure__option">
              タグの名前
              <select value={view.tag} onChange={(event) => choose("tag", event.target.value)}>
                {view.tag_keys.map((key) => (
                  <option key={key} value={key}>
                    {key}
                  </option>
                ))}
              </select>
            </label>
          )}
          <Breakdown view={view} dimension={dimension} />
        </figure>
      </div>
    </section>
  );
}

/** 費用を、まだ読めていないとき。読んでいる途中は、数秒おきに聞き直している。 */
export function CostNotReady({ state }: { state: "pending" | "failed" }) {
  return state === "pending" ? (
    <Callout title="費用を集計しています">
      <p>Azure から読んでいます。1 分ほどで、この画面に出ます（開いたままで、切り替わります）。</p>
    </Callout>
  ) : (
    <Callout tone="warn" title="費用を読めませんでした">
      <p>
        Azure が混んでいるか、費用を読む権限がありません。10 分ほどして、もう一度開いてください。
      </p>
    </Callout>
  );
}

/** 月の切り替え。今月と前月。 */
export function Months({
  months,
  month,
  choose,
}: {
  months: string[];
  month: string;
  choose: (month: string) => void;
}) {
  return (
    <fieldset className="segmented">
      <legend className="visually-hidden">月</legend>
      {months.map((item, index) => (
        <button key={item} type="button" aria-pressed={item === month} onClick={() => choose(item)}>
          {index === 0 ? "今月" : "前月"}（{monthName(item)}）
        </button>
      ))}
    </fieldset>
  );
}

function Figures({ view, current }: { view: Ready; current: boolean }) {
  const { currency, total, compared, forecast, budget, allocation } = view;
  const against = forecast ?? total;
  return (
    <ul className="tiles">
      <li>
        <Tile label={current ? "ここまでの費用" : "1 か月の費用"} value={money(total, currency)}>
          {compared !== null && (
            <>
              前月の同じ日までは {money(compared, currency)}
              {change(total, compared) && `（${change(total, compared)}）`}
            </>
          )}
        </Tile>
      </li>
      <li>
        <Tile
          label={current ? "月末の見込み" : "予算との比較"}
          value={budget === null ? money(against, currency) : percent(against / budget)}
        >
          {budget === null ? (
            "予算は決めていません"
          ) : (
            <>
              <BudgetMeter amount={against} budget={budget} />
              {current && `見込み ${money(against, currency)} ／ `}予算 {money(budget, currency)}
            </>
          )}
        </Tile>
      </li>
      {allocation && (
        <li>
          <Tile
            label="基盤の費用の負担"
            value={allocation.state === "ready" ? money(allocation.amount, currency) : "集計中"}
          >
            {allocation.state === "ready" && (
              <>
                基盤の費用 {money(allocation.platform_total, currency)} の{" "}
                {percent(allocation.share, 1)}。
              </>
            )}
            <Link to={`/costs?month=${view.month}`}>内訳と計算の式</Link>
          </Tile>
        </li>
      )}
    </ul>
  );
}

function Daily({ view, current }: { view: Ready; current: boolean }) {
  const [table, setTable] = useState(false);
  const title = `日ごとの費用（${view.currency}）`;
  return (
    <figure className="figure">
      <figcaption className="figure__head">
        <span className="figure__title">{title}</span>
        <button
          type="button"
          className="button button--ghost"
          aria-pressed={table}
          onClick={() => setTable(!table)}
        >
          表で見る
        </button>
      </figcaption>
      {table ? (
        <table className="plain figure__table">
          <thead>
            <tr>
              <th scope="col">日付</th>
              <th scope="col">費用</th>
            </tr>
          </thead>
          <tbody>
            {view.days.map((day) => (
              <tr key={day.date}>
                <th scope="row">{dayName(day.date)}</th>
                <td>{money(day.cost, view.currency)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <Columns
          title={title}
          columns={view.days.map((day) => ({
            key: day.date,
            label: dayName(day.date),
            value: day.cost,
          }))}
          format={(value) => money(value, view.currency)}
          axis={(_, index) => (index === 0 || (index + 1) % 5 === 0 ? `${index + 1}` : "")}
        />
      )}
      {current && <p className="figure__note">最後の日（今日）の分は、まだ途中の額です。</p>}
    </figure>
  );
}

function Breakdown({ view, dimension }: { view: Ready; dimension: Dimension }) {
  const label = DIMENSIONS.find((item) => item.key === dimension)?.label ?? "";
  const rows: CostRow[] = view.by[dimension] ?? [];
  if (dimension === "tag" && view.tag_keys.length === 0) {
    return <p className="figure__note">タグの付いたリソースに、費用がありません。</p>;
  }
  if (rows.length === 0) return <p className="figure__note">この月の費用は、ありません。</p>;
  const bars: Bar[] = rows.map((row) => {
    const resource = dimension === "resource" ? resourceName(row.name) : null;
    return {
      key: row.name,
      title: resource ? row.name : undefined,
      name: resource ? (
        <>
          {resource.name}
          {resource.where && <small>{resource.where}</small>}
        </>
      ) : (
        row.name
      ),
      value: row.cost,
      // まとめた行（その他）は、色を抑える。
      quiet: row.name.startsWith("その他（"),
    };
  });
  return (
    <Ranked
      caption={`${label}ごとの費用`}
      head={[label, "費用"]}
      bars={bars}
      format={(value) => money(value, view.currency)}
    />
  );
}
