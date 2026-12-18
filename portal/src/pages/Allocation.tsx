// 基盤の費用と、その配賦。計算の式、基盤の費用の内訳、払い出しごとの割合と負担額を見せる。
import { Link, useSearchParams } from "react-router";
import { type Allocation, type Session, useAllocation } from "../api";
import { Callout } from "../components/Callout";
import { Ranked, Tile } from "../components/Charts";
import { ErrorState, Loading } from "../components/States";
import { money, monthName, percent } from "../format";
import { CostNotReady, Months } from "./SubscriptionCosts";

type Ready = Extract<Allocation, { state: "ready" }>;

export function AllocationPage({ session }: { session: Session }) {
  const [params, setParams] = useSearchParams();
  const { deployed } = session.platform;
  const allocation = useAllocation(params.get("month") ?? "", deployed);
  return (
    <>
      <header className="entry">
        <h1 className="entry__title">基盤の費用と配賦</h1>
        <div className="entry__body">
          <p>
            ハブのネットワーク、ログ、ポリシー、このポータルなど、みんなで使う基盤の費用は、払い出したサブスクリプションの費用に比例して、利用者が負担します。ここでは、基盤の費用の内訳と、負担額の計算を確かめられます。
          </p>
        </div>
      </header>
      {!deployed ? (
        <Callout tone="warn" title="基盤がデプロイされていません">
          <p>費用の表示は、基盤がある間だけ使えます。</p>
        </Callout>
      ) : allocation.isPending ? (
        <Loading label="費用を読み込んでいます" />
      ) : allocation.isError ? (
        <ErrorState error={allocation.error} onRetry={() => allocation.refetch()} />
      ) : allocation.data.state !== "ready" ? (
        <CostNotReady state={allocation.data.state} />
      ) : (
        <div data-stale={allocation.isPlaceholderData || undefined}>
          <div className="filters">
            <Months
              months={allocation.data.months}
              month={allocation.data.month}
              choose={(month) => setParams({ month }, { replace: true })}
            />
          </div>
          <Shares view={allocation.data} admin={session.user.admin} />
        </div>
      )}
    </>
  );
}

const RULES = {
  proportional: "",
  equal: "この月は、どの払い出しにも費用がないので、等分しています。",
  none: "払い出したサブスクリプションがないので、配賦していません。",
};

function Shares({ view, admin }: { view: Ready; admin: boolean }) {
  const { currency, platform, base, rows } = view;
  const mine = rows.reduce((sum, row) => sum + row.allocated, 0);
  const format = (value: number) => money(value, currency);
  return (
    <>
      <section className="entry" aria-labelledby="shares-title">
        <h2 className="entry__title" id="shares-title">
          {monthName(view.month)}の配賦
        </h2>
        {view.provisional && (
          <p className="entry__note">
            今月の分は、ここまでの実費で計算した見込みです。月が替わると、前月の分として固まります。
          </p>
        )}
        <div className="entry__body">
          <ul className="tiles">
            <li>
              <Tile label="基盤の費用" value={format(platform.total)}>
                基盤用と、常設部分用のサブスクリプションの合計
              </Tile>
            </li>
            <li>
              <Tile label="払い出し全体の費用" value={format(base)}>
                割合を出すときの分母
              </Tile>
            </li>
            {!admin && (
              <li>
                <Tile label="あなたのサブスクリプションの負担" value={format(mine)}>
                  下の表の負担額の合計
                </Tile>
              </li>
            )}
          </ul>
          <p className="formula">
            負担額 ＝ 基盤の費用 × （そのサブスクリプションの費用 ÷ 払い出し全体の費用）
          </p>
          <p className="entry__note">
            {RULES[view.rule]}
            通貨の最小の単位に丸め、負担額の合計が、基盤の費用にちょうど合うようにしています。
          </p>
          {rows.length > 0 && (
            <table className="plain stack">
              <caption className="visually-hidden">払い出しごとの負担額</caption>
              <thead>
                <tr>
                  <th scope="col">サブスクリプション</th>
                  <th scope="col">費用</th>
                  <th scope="col">割合</th>
                  <th scope="col">負担額</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id}>
                    <th scope="row">
                      <Link to={`/subscriptions/${row.id}`}>{row.name}</Link>
                    </th>
                    <td data-label="費用">{format(row.cost)}</td>
                    <td data-label="割合">{percent(row.share, 1)}</td>
                    <td data-label="負担額">{format(row.allocated)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {!admin && (
            <p className="entry__note">
              表には、あなたが Azure のロールを持っているサブスクリプションの分だけを出しています。
            </p>
          )}
        </div>
      </section>

      <section className="entry" aria-labelledby="platform-title">
        <h2 className="entry__title" id="platform-title">
          基盤の費用の内訳
        </h2>
        <div className="entry__body">
          <figure className="figure">
            <figcaption className="figure__head">
              <span className="figure__title">サブスクリプションごと</span>
            </figcaption>
            <Ranked
              caption="基盤の費用（サブスクリプションごと）"
              head={["サブスクリプション", "費用"]}
              bars={platform.subscriptions.map((row) => ({
                key: row.name,
                name: row.name,
                value: row.cost,
              }))}
              format={format}
            />
          </figure>
          <figure className="figure">
            <figcaption className="figure__head">
              <span className="figure__title">サービスごと</span>
            </figcaption>
            {platform.services.length === 0 ? (
              <p className="figure__note">この月の費用は、ありません。</p>
            ) : (
              <Ranked
                caption="基盤の費用（サービスごと）"
                head={["サービス", "費用"]}
                bars={platform.services.map((row) => ({
                  key: row.name,
                  name: row.name,
                  value: row.cost,
                  quiet: row.name.startsWith("その他（"),
                }))}
                format={format}
              />
            )}
          </figure>
        </div>
      </section>
    </>
  );
}
