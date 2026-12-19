// 管理の画面の、Entra ID のログ（FR-MGT-04）。運用ログのワークスペースに届いているかを見せる。
// 送る設定は、テナント全体の設定なので、テナントの管理者が種まきで作る（パイプラインには作れない）。

import { Link } from "react-router";
import { useEntraLogs } from "../api";
import { Callout } from "../components/Callout";
import { ErrorState, Loading } from "../components/States";

const WHEN = new Intl.DateTimeFormat("ja-JP", { dateStyle: "medium", timeStyle: "short" });
const COUNT = new Intl.NumberFormat("ja-JP");

export function EntraLogsSection({ deployed }: { deployed: boolean }) {
  return (
    <section className="entry" aria-labelledby="entra-logs-title">
      <h2 className="entry__title" id="entra-logs-title">
        Entra ID のログ
      </h2>
      <p className="entry__note">
        監査ログとサインインログを、運用ログのワークスペースに 365 日保管します
      </p>
      <div className="entry__body">
        {deployed ? (
          <EntraLogs />
        ) : (
          <p>基盤がデプロイされると、ログが届いているかを、ここで確かめられます。</p>
        )}
      </div>
    </section>
  );
}

function EntraLogs() {
  const logs = useEntraLogs();
  if (logs.isPending) return <Loading rows={2} />;
  if (logs.isError) return <ErrorState error={logs.error} onRetry={() => logs.refetch()} />;
  const { days, logs: items } = logs.data;
  return (
    <>
      {items.every((item) => item.rows === 0) && (
        <Callout tone="warn" title="Entra ID のログが届いていません">
          <p>
            送る設定は、テナント全体の設定なので、パイプラインでは作れません。テナントの管理者（グローバル管理者）が、手元のリポジトリで
            <code>uv run alzkit seed apply</code>
            を実行すると、送り始めます。最初のデプロイの後に、1 回だけです。
          </p>
          <p>
            手順は、<Link to="/docs/OPS-002">基盤のデプロイと削除の手順</Link>
            の「Entra ID のログを送る」にあります。届き始めるまで、15 分ほどかかります。
          </p>
        </Callout>
      )}
      <table className="plain" aria-label="Entra ID のログの届き方">
        <thead>
          <tr>
            <th scope="col">種類</th>
            <th scope="col" className="num">
              直近 {days} 日
            </th>
            <th scope="col">最後に届いた</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.category}>
              <td>
                {item.title}
                <br />
                <code>{item.table}</code>
              </td>
              <td className="num">{COUNT.format(item.rows)} 件</td>
              <td>{item.last ? WHEN.format(new Date(item.last)) : "なし"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="entry__note">
        アプリのサインインは、シークレットか証明書でサインインするアプリがなければ、ありません。この基盤の
        ID は、どれもマネージド ID です。
      </p>
    </>
  );
}
