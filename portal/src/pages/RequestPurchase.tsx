// 予約の購入の申請の、フォームのまわり。これまでに買った予約、選べる SKU、出す前の概算。
// 概算は、小売価格から出す。承認のあと、買う直前に、Azure の見積もりで上限と比べ直す。
import { Calculator } from "lucide-react";
import { useState } from "react";
import { ApiError, type Estimate, type Problem, post, usePurchaseSkus } from "../api";
import { Callout } from "../components/Callout";
import { listId } from "../components/SchemaForm";
import { money } from "../format";

type Item = Record<string, unknown>;

const TERMS: Record<string, string> = { P1M: "1 か月", P1Y: "1 年", P3Y: "3 年" };

/** 足す予約の、SKU の欄に付ける一覧の位置。 */
export function skuLists(value: Item) {
  return items(value).map((_, index) => `/purchases/${index}/sku`);
}

function items(value: Item): Item[] {
  return Array.isArray(value.purchases) ? (value.purchases as Item[]) : [];
}

/** これまでに買った予約。変えることも消すこともできないので、見せるだけ。 */
export function Bought({ existing }: { existing: Item[] }) {
  if (existing.length === 0) return null;
  return (
    <section className="purchase__bought" aria-labelledby="bought">
      <h2 className="form__legend" id="bought">
        これまでに買った予約
      </h2>
      <table className="plain stack">
        <thead>
          <tr>
            <th scope="col">名前</th>
            <th scope="col">種類と SKU</th>
            <th scope="col">リージョン</th>
            <th scope="col">数</th>
            <th scope="col">期間</th>
          </tr>
        </thead>
        <tbody>
          {existing.map((item) => (
            <tr key={String(item.name)}>
              <td data-label="名前" className="mono">
                {String(item.name)}
              </td>
              <td data-label="種類と SKU">
                {String(item.resource_type)} / <span className="mono">{String(item.sku)}</span>
              </td>
              <td data-label="リージョン">{String(item.location ?? "場所を問わない")}</td>
              <td data-label="数">{String(item.quantity)}</td>
              <td data-label="期間">{TERMS[String(item.term)] ?? String(item.term)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

/** 足す予約ごとの、選べる SKU（予約のカタログから）。SKU の欄が、この一覧を使う。 */
export function SkuLists({ landingZone, value }: { landingZone: string; value: Item }) {
  return (
    <>
      {items(value).map((item, index) => (
        <SkuList
          // biome-ignore lint/suspicious/noArrayIndexKey: 並びの中の位置が、欄の位置
          key={index}
          id={listId(`/purchases/${index}/sku`)}
          landingZone={landingZone}
          resourceType={typeof item.resource_type === "string" ? item.resource_type : ""}
          location={typeof item.location === "string" ? item.location : ""}
        />
      ))}
    </>
  );
}

function SkuList({
  id,
  landingZone,
  resourceType,
  location,
}: {
  id: string;
  landingZone: string;
  resourceType: string;
  location: string;
}) {
  const skus = usePurchaseSkus(landingZone, resourceType, location);
  return (
    <datalist id={id}>
      {(skus.data ?? []).map((sku) => (
        <option key={sku} value={sku} />
      ))}
    </datalist>
  );
}

/** 出す前の概算。押したときの内容で出す。 */
export function EstimatePanel({ landingZone, value }: { landingZone: string; value: Item }) {
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState<Estimate | null>(null);
  const [error, setError] = useState("");
  const [problems, setProblems] = useState<Problem[]>([]);

  const run = async () => {
    setBusy(true);
    setError("");
    setProblems([]);
    setFound(null);
    try {
      setFound(
        await post<Estimate>("/api/purchases/estimate", { landing_zone: landingZone, value }),
      );
    } catch (failure) {
      if (failure instanceof ApiError && failure.problems.length > 0) setProblems(failure.problems);
      else setError(failure instanceof Error ? failure.message : "概算を出せませんでした。");
    }
    setBusy(false);
  };

  return (
    <section className="purchase__estimate" aria-labelledby="estimate" aria-live="polite">
      <h2 className="form__legend" id="estimate">
        概算
      </h2>
      <p className="form__help">
        小売価格から出した、期間の全体の総額です。承認のあと、買う直前に、Azure
        の見積もりで上限と比べ直します。
      </p>
      <p>
        <button type="button" className="button button--ghost" onClick={run} disabled={busy}>
          <Calculator size={15} aria-hidden="true" />
          {busy ? "出しています" : "概算を出す"}
        </button>
      </p>
      {error && <Callout tone="danger" title={error} />}
      {problems.length > 0 && (
        <Callout tone="warn" title="先に、フォームを埋めてください">
          <ul>
            {problems.map((problem) => (
              <li key={`${problem.location} ${problem.message}`}>{problem.message}</li>
            ))}
          </ul>
        </Callout>
      )}
      {found && <EstimateTable estimate={found} />}
    </section>
  );
}

/** 概算の表。申請の画面でも使う。 */
export function EstimateTable({ estimate }: { estimate: Estimate }) {
  const over = estimate.total > estimate.limit;
  const unknown = estimate.items.some((item) => item.amount === null);
  return (
    <>
      <table className="plain stack" aria-label="予約ごとの概算">
        <thead>
          <tr>
            <th scope="col">名前</th>
            <th scope="col" className="num">
              概算
            </th>
          </tr>
        </thead>
        <tbody>
          {estimate.items.map((item) => (
            <tr key={item.name}>
              <td data-label="名前" className="mono">
                {item.name}
              </td>
              <td data-label="概算" className="num">
                {item.amount === null ? item.problem : money(item.amount, estimate.currency)}
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">合計（上限 {money(estimate.limit, estimate.currency)}）</th>
            <td className="num">{money(estimate.total, estimate.currency)}</td>
          </tr>
        </tfoot>
      </table>
      {over && (
        <Callout tone="danger" title="1 回の申請の上限を超えています">
          <p>分けて申請するか、基盤管理者に上限を上げてもらってください。</p>
        </Callout>
      )}
      {unknown && (
        <Callout tone="warn" title="金額を出せない予約があります">
          <p>SKU、期間、支払い方法の組み合わせを、確かめてください。</p>
        </Callout>
      )}
    </>
  );
}
