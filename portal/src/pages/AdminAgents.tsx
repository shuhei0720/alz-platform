// 管理の画面の、エージェントの部分。調査の入り口と、利用状況（FR-AGT-07、FR-AGT-11、FR-AGT-12）。

import { Search } from "lucide-react";
import { useId } from "react";
import { Link } from "react-router";
import { type AgentEvaluation, type AgentModel, type AgentStats, useAgentStats } from "../api";
import { Badge } from "../components/Badge";
import { Empty, ErrorState, Loading } from "../components/States";
import { count, dateName, monthName } from "../format";
import { AGENTS, pathOf } from "./Agents";
import { when } from "./Requests";

/** 調査のエージェントの入り口。 */
export function InvestigateSection() {
  const id = useId();
  return (
    <section className="entry" aria-labelledby={id}>
      <h2 className="entry__title" id={id}>
        調査
      </h2>
      <p className="entry__note">基盤で起きたことを、エージェントと調べる</p>
      <div className="entry__body">
        <p>{AGENTS.investigate.summary}</p>
        <p className="steps__actions">
          <Link className="button" to="/admin/investigate">
            <Search size={15} aria-hidden="true" />
            調査を始める
          </Link>
        </p>
      </div>
    </section>
  );
}

/** 今月の利用状況、モデルの版と廃止の予定、最後の評価、回答の評価、最近の相談。 */
export function AgentStatsSection() {
  const id = useId();
  const stats = useAgentStats(true);
  return (
    <section className="entry" aria-labelledby={id}>
      <h2 className="entry__title" id={id}>
        エージェントの利用状況
      </h2>
      <p className="entry__note">
        {stats.data ? `${monthName(stats.data.month)}の分。` : ""}
        費用は、トークン数とモデルの単価から出した目安です。
      </p>
      <div className="entry__body">
        {stats.isPending ? (
          <Loading label="利用状況を読み込んでいます" rows={2} />
        ) : stats.isError ? (
          <ErrorState error={stats.error} onRetry={() => stats.refetch()} />
        ) : (
          <Stats stats={stats.data} />
        )}
      </div>
    </section>
  );
}

function yen(value: number) {
  return `${new Intl.NumberFormat("ja-JP", { maximumFractionDigits: 1 }).format(value)} 円`;
}

function Stats({ stats }: { stats: AgentStats }) {
  const { feedback } = stats;
  return (
    <>
      <h3>エージェントとモデルごと</h3>
      {stats.agents.length === 0 ? (
        <p>今月は、まだ使われていません。</p>
      ) : (
        <table className="plain stack" aria-label="エージェントとモデルごと">
          <thead>
            <tr>
              <th scope="col">エージェント</th>
              <th scope="col">モデル</th>
              <th scope="col">回答</th>
              <th scope="col">トークン</th>
              <th scope="col">費用の目安</th>
            </tr>
          </thead>
          <tbody>
            {stats.agents.map((item) => (
              <tr key={`${item.agent} ${item.model}`}>
                <th scope="row">{item.title}</th>
                <td data-label="モデル">{item.model}</td>
                <td data-label="回答">{count(item.answers)} 回</td>
                <td data-label="トークン">{count(item.tokens)}</td>
                <td data-label="費用の目安">{yen(item.yen)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {stats.users.length > 0 && (
        <>
          <h3>利用者ごと</h3>
          <table className="plain stack" aria-label="利用者ごと">
            <thead>
              <tr>
                <th scope="col">利用者</th>
                <th scope="col">回答</th>
                <th scope="col">トークン</th>
                <th scope="col">費用の目安</th>
              </tr>
            </thead>
            <tbody>
              {stats.users.map((item) => (
                <tr key={item.name}>
                  <th scope="row">
                    {item.name} {item.admin && <Badge>基盤管理者</Badge>}
                  </th>
                  <td data-label="回答">{count(item.answers)} 回</td>
                  <td data-label="トークン">{count(item.tokens)}</td>
                  <td data-label="費用の目安">{yen(item.yen)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      <h3>モデルの版と廃止の予定</h3>
      <Models models={stats.models} />

      <h3>最後の評価</h3>
      <Evaluation evaluation={stats.evaluation} />

      <h3>回答の評価</h3>
      <p>
        役に立った {count(feedback.good)} 件・役に立たなかった {count(feedback.bad)}{" "}
        件。役に立たなかった相談は、エージェントの評価（tests/agents/）に足す候補です。
      </p>
      {feedback.bad_recent.length > 0 && (
        <ul className="linklist">
          {feedback.bad_recent.map((item) => (
            <li key={`${item.conversation} ${item.at}`}>
              <Link to={pathOf(item.agent, item.conversation)}>{item.question}</Link>
              <span className="linklist__meta">
                {item.title}・{item.who}・{when(item.at)}
              </span>
            </li>
          ))}
        </ul>
      )}

      <h3>最近の相談</h3>
      {stats.recent.length === 0 ? (
        <Empty title="今月の相談は、まだありません" />
      ) : (
        <ul className="linklist">
          {stats.recent.map((item) => (
            <li key={item.conversation}>
              <Link to={pathOf(item.agent, item.conversation)}>{item.title}</Link>
              <span className="linklist__meta">
                {AGENTS[item.agent].title}・{item.who}・{when(item.at)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** 廃止まで、これより短いものに印を付ける（日）。版の更新は、評価に合格してから（ADR-0036）。 */
const SOON = 90;

function Models({ models }: { models: AgentModel[] }) {
  return (
    <table className="plain stack" aria-label="モデルの版と廃止の予定">
      <thead>
        <tr>
          <th scope="col">モデル</th>
          <th scope="col">版</th>
          <th scope="col">使っているところ</th>
          <th scope="col">廃止の予定</th>
        </tr>
      </thead>
      <tbody>
        {models.map((model) => (
          <tr key={`${model.name} ${model.version}`}>
            <th scope="row">{model.name}</th>
            <td data-label="版">{model.version}</td>
            <td data-label="使っているところ">{model.uses.join("、") || "使っていない"}</td>
            <td data-label="廃止の予定">
              <Retires model={model} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Retires({ model }: { model: AgentModel }) {
  if (!model.known) return <>確かめられません（Foundry から読めませんでした）</>;
  if (!model.retires) return <>決まっていません</>;
  const days = Math.ceil((new Date(model.retires).getTime() - Date.now()) / 86_400_000);
  return (
    <>
      {dateName(model.retires)}{" "}
      {days <= SOON && (
        <Badge tone={days <= 30 ? "danger" : "warn"}>あと {Math.max(days, 0)} 日</Badge>
      )}
    </>
  );
}

function Verdict({ passed }: { passed: boolean }) {
  return passed ? <Badge tone="ok">合格</Badge> : <Badge tone="danger">不合格</Badge>;
}

/** 最後の評価。配る前と週 1 回、決まった質問を本物のモデルに聞いて確かめる（ADR-0036）。 */
function Evaluation({ evaluation }: { evaluation: AgentEvaluation }) {
  const { result } = evaluation;
  if (evaluation.state === "unknown") {
    return <p>確かめられません（評価の結果を読めませんでした）。</p>;
  }
  if (!result) {
    return (
      <p>
        まだ評価していません。エージェントを変えて main にマージしたときと、週 1
        回、パイプラインが評価します。
      </p>
    );
  }
  const passed = result.cases.filter((item) => item.passed).length;
  return (
    <>
      <p>
        {when(result.at)}・<Verdict passed={result.passed} />・{count(result.cases.length)} 問のうち{" "}
        {count(passed)} 問が合格・費用の目安 {yen(result.yen)}・コミット {result.commit.slice(0, 7)}
      </p>
      <table className="plain stack" aria-label="評価の質問ごと">
        <thead>
          <tr>
            <th scope="col">質問</th>
            <th scope="col">エージェント</th>
            <th scope="col">判定</th>
            <th scope="col">点</th>
            <th scope="col">理由</th>
          </tr>
        </thead>
        <tbody>
          {result.cases.map((item) => (
            <tr key={item.case}>
              <th scope="row">{item.case}</th>
              <td data-label="エージェント">{AGENTS[item.agent].title}</td>
              <td data-label="判定">
                <Verdict passed={item.passed} />
                {item.passed && item.attempts > 1 && "（2 回目で合格）"}
              </td>
              <td data-label="点">{item.score ?? "採点なし"}</td>
              <td data-label="理由">
                {[...item.problems, item.reason].filter(Boolean).join("。")}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
