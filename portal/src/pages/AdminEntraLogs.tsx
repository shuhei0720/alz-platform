// 管理の画面の、Entra ID のログ（FR-MGT-04）。運用ログのワークスペースに届いているかを見せる。
// 送る設定は、テナント全体の設定なので、テナントの管理者が種まきで作る（パイプラインには作れない）。

import type { ReactNode } from "react";
import { Link } from "react-router";
import { useEntraLogs } from "../api";
import { Callout } from "../components/Callout";
import { ErrorState, Loading } from "../components/States";
import { count } from "../format";
import { defineText, locale, useText } from "../i18n";

const TEXT = defineText(
  {
    title: "Entra ID のログ",
    note: "監査ログとサインインログを、運用ログのワークスペースに 365 日保管します",
    notDeployed: "基盤がデプロイされると、ログが届いているかを、ここで確かめられます。",
    missing: "Entra ID のログが届いていません",
    seed: (command: ReactNode) => (
      <>
        送る設定は、テナント全体の設定なので、パイプラインでは作れません。テナントの管理者（グローバル管理者）が、手元のリポジトリで
        {command}を実行すると、送り始めます。最初のデプロイの後に、1 回だけです。
      </>
    ),
    steps: (link: ReactNode) => (
      <>
        手順は、{link}の「Entra ID のログを送る」にあります。届き始めるまで、15 分ほどかかります。
      </>
    ),
    stepsLink: "基盤のデプロイと削除の手順",
    table: "Entra ID のログの届き方",
    kind: "種類",
    recent: (days: number) => `直近 ${days} 日`,
    last: "最後に届いた",
    rows: (rows: number) => `${count(rows)} 件`,
    never: "なし",
    apps: "アプリのサインインは、シークレットか証明書でサインインするアプリがなければ、ありません。この基盤の ID は、どれもマネージド ID です。",
  },
  {
    title: "Entra ID logs",
    note: "Audit logs and sign-in logs are kept for 365 days in the operations log workspace",
    notDeployed: "Once the platform is deployed, you can check here whether the logs arrive.",
    missing: "Entra ID logs are not arriving",
    seed: (command: ReactNode) => (
      <>
        Sending the logs is a setting of the whole tenant, so the pipeline cannot create it. A
        tenant administrator (Global Administrator) starts sending them by running {command} in a
        local clone of the repository. This is needed only once, after the first deployment.
      </>
    ),
    steps: (link: ReactNode) => (
      <>
        The steps are in "Sending Entra ID logs" in {link}. The logs start arriving after about 15
        minutes.
      </>
    ),
    stepsLink: "Deploying and destroying the landing zone",
    table: "Arrival of Entra ID logs",
    kind: "Type",
    recent: (days: number) => (days === 1 ? "Last day" : `Last ${days} days`),
    last: "Last arrived",
    rows: (rows: number) => `${count(rows)} ${rows === 1 ? "record" : "records"}`,
    never: "Never",
    apps: "App sign-ins appear only if there are apps that sign in with a secret or certificate. Every identity of this platform is a managed identity.",
  },
);

/** 日時を、日付と時刻で。 */
function when(value: string) {
  return new Intl.DateTimeFormat(locale(), { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(value),
  );
}

export function EntraLogsSection({ deployed }: { deployed: boolean }) {
  const text = useText(TEXT);
  return (
    <section className="entry" aria-labelledby="entra-logs-title">
      <h2 className="entry__title" id="entra-logs-title">
        {text.title}
      </h2>
      <p className="entry__note">{text.note}</p>
      <div className="entry__body">{deployed ? <EntraLogs /> : <p>{text.notDeployed}</p>}</div>
    </section>
  );
}

function EntraLogs() {
  const text = useText(TEXT);
  const logs = useEntraLogs();
  if (logs.isPending) return <Loading rows={2} />;
  if (logs.isError) return <ErrorState error={logs.error} onRetry={() => logs.refetch()} />;
  const { days, logs: items } = logs.data;
  return (
    <>
      {items.every((item) => item.rows === 0) && (
        <Callout tone="warn" title={text.missing}>
          <p>{text.seed(<code>uv run alzkit seed apply</code>)}</p>
          <p>{text.steps(<Link to="/docs/OPS-002">{text.stepsLink}</Link>)}</p>
        </Callout>
      )}
      <table className="plain" aria-label={text.table}>
        <thead>
          <tr>
            <th scope="col">{text.kind}</th>
            <th scope="col" className="num">
              {text.recent(days)}
            </th>
            <th scope="col">{text.last}</th>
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
              <td className="num">{text.rows(item.rows)}</td>
              <td>{item.last ? when(item.last) : text.never}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="entry__note">{text.apps}</p>
    </>
  );
}
