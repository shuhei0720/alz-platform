// エージェントとの相談（FR-AGT-01〜13）。構成の相談と問い合わせは全員が、調査は基盤管理者だけが使う。
// 相談を始め、続きを聞き、回答に評価を付ける。構成の相談の推奨の構成からは、払い出しの申請を始められる。
// 使える量（2 つの枠）を、質問の欄のそばに出す。基盤管理者には上限がない。

import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowUpRight,
  FilePlus2,
  LoaderCircle,
  MessageSquarePlus,
  Send,
  ThumbsDown,
  ThumbsUp,
  Wrench,
} from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useId, useState } from "react";
import ReactMarkdown from "react-markdown";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import remarkGfm from "remark-gfm";
import {
  type AgentKind,
  type AgentUsage,
  ApiError,
  type Conversation,
  type Proposal,
  post,
  type Session,
  type ToolUse,
  type Turn,
  useAgentUsage,
  useConversation,
  useConversations,
  useSubscriptions,
} from "../api";
import { Badge } from "../components/Badge";
import { Callout } from "../components/Callout";
import { Table } from "../components/Markdown";
import { Empty, ErrorState, Loading } from "../components/States";
import { count } from "../format";
import { when } from "./Requests";

type Agent = {
  title: string;
  /** 何を相談できるか。 */
  summary: string;
  /** 質問の欄の、書き方の例。 */
  example: string;
};

export const AGENTS: Record<AgentKind, Agent> = {
  consult: {
    title: "構成の相談",
    summary:
      "作りたいものを伝えると、基盤の設計と決まり、利用者ガイド、Microsoft Learn の文書を踏まえて、推奨の構成（払い出し先、VNet の大きさ、使うサービス、月額の概算）を出します。推奨の構成から、払い出しの申請を始められます。使い始める前でも、使い始めた後でも、相談できます。",
    example:
      "例: 社内向けの問い合わせ窓口の Web アプリを作りたい。使うのは社員 300 人ほどで、社内のデータベースにつなぐ。予算は月 2 万円まで。",
  },
  inquiry: {
    title: "問い合わせ",
    summary:
      "基盤の使い方や決まり、申請の進み具合、サブスクリプションの状態（セキュリティ、準拠、費用、払い出しの定義）について、基盤の文書と Microsoft Learn を踏まえて答えます。どう作ればよいかを聞くと、推奨の構成も出します。エージェントで解決しないときは、基盤管理者への問い合わせを案内します。",
    example: "例: ポリシーの適用除外は、どう申請すればいいですか。",
  },
  investigate: {
    title: "調査",
    summary:
      "テナント全体の構成、ログ（アクティビティログ、正常性、アラート、Defender for Cloud のアラート）、基盤のパイプラインと申請の履歴を読んで、いつ何が起きたか、影響の範囲、考えられる原因、次にやることをまとめます。",
    example:
      "例: 昨日の夜から、sales-portal のルートテーブルの更新が失敗している。何が起きたか調べて。",
  },
};

/** 相談の種類の画面。調査は、管理の下に置く。 */
function homeOf(agent: AgentKind) {
  if (agent === "investigate") return "/admin/investigate";
  return agent === "inquiry" ? "/consult?agent=inquiry" : "/consult";
}

/** 1 つの相談の画面。 */
export function pathOf(agent: AgentKind, id: string) {
  return agent === "investigate" ? `/admin/investigate/${id}` : `/consult/${id}`;
}

const TABS: AgentKind[] = ["consult", "inquiry"];

/**
 * 相談の画面（全員）。構成の相談と、問い合わせを、耳で切り替える。
 * 構成図から開くときは、`?subscription=` に、選んだサブスクリプションが入っている。
 */
export function AgentsPage({ session }: { session: Session }) {
  const [params] = useSearchParams();
  const agent: AgentKind = params.get("agent") === "inquiry" ? "inquiry" : "consult";
  const subscription = params.get("subscription") ?? "";
  return (
    <>
      <header className="entry">
        <h1 className="entry__title">相談</h1>
        <div className="entry__body">
          <p>
            AI のエージェントに、Azure
            とこの基盤のことを相談できます。エージェントは読むだけで、Azure
            を変えることはありません。答えは誤ることがあるので、大事なことは、根拠の文書と申請で確かめてください。
          </p>
        </div>
      </header>
      <nav className="tabs" aria-label="相談の種類">
        {TABS.map((key) => (
          <Link
            key={key}
            to={`?agent=${key}`}
            replace
            aria-current={key === agent ? "page" : undefined}
          >
            {AGENTS[key].title}
          </Link>
        ))}
      </nav>
      <AgentSection
        key={`${agent} ${subscription}`}
        agent={agent}
        admin={session.user.admin}
        subscription={subscription}
      />
    </>
  );
}

/** 調査の画面（基盤管理者）。お知らせから開くときは、`?q=` に調べることが入っている。 */
export function InvestigatePage({ session }: { session: Session }) {
  const [params] = useSearchParams();
  if (!session.user.admin) {
    return (
      <Empty title="基盤管理者だけが使えます">
        <p>
          調査のエージェントは、基盤管理者のためのものです。<Link to="/consult">相談</Link>
          は、だれでも使えます。
        </p>
      </Empty>
    );
  }
  return (
    <>
      <header className="entry">
        <p className="entry__stamp">
          <Link to="/admin">管理</Link> › 調査
        </p>
        <h1 className="entry__title">調査</h1>
        <div className="entry__body">
          <p>
            基盤で起きたことの調査を、エージェントに手伝わせます。エージェントは読むだけで、Azure
            を変えることはありません。
          </p>
        </div>
      </header>
      <AgentSection
        key={params.get("q") ?? ""}
        agent="investigate"
        admin
        initial={params.get("q") ?? ""}
      />
    </>
  );
}

function AgentSection({
  agent,
  admin,
  initial = "",
  subscription = "",
}: {
  agent: AgentKind;
  admin: boolean;
  /** はじめに入れておく質問。 */
  initial?: string;
  /** はじめに選んでおくサブスクリプション。 */
  subscription?: string;
}) {
  const id = useId();
  return (
    <>
      <section className="entry" aria-labelledby={id}>
        <h2 className="entry__title" id={id}>
          新しい{agent === "investigate" ? "調査" : "相談"}
        </h2>
        <div className="entry__body">
          <p>{AGENTS[agent].summary}</p>
          <Starter agent={agent} admin={admin} initial={initial} chosen={subscription} />
        </div>
      </section>
      <History agent={agent} />
    </>
  );
}

// --- 始める ----------------------------------------------------------------

function Starter({
  agent,
  admin,
  initial,
  chosen,
}: {
  agent: AgentKind;
  admin: boolean;
  initial: string;
  chosen: string;
}) {
  const navigate = useNavigate();
  const [question, setQuestion] = useState(initial);
  const [subscription, setSubscription] = useState(chosen);
  const asking = useAsking();

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const answered = await asking.ask("/api/agents/conversations", {
      agent,
      subscription_id: subscription,
      question,
    });
    if (answered) navigate(pathOf(agent, answered.id));
  };

  return (
    <form className="form" onSubmit={submit} noValidate>
      {agent !== "investigate" && (
        <SubscriptionChoice
          admin={admin}
          value={subscription}
          onChange={setSubscription}
          disabled={asking.busy}
        />
      )}
      <QuestionField
        label={agent === "investigate" ? "調べること" : "相談したいこと"}
        help={AGENTS[agent].example}
        value={question}
        onChange={setQuestion}
        disabled={asking.busy}
      />
      {asking.status}
      <Actions busy={asking.busy} empty={!question.trim()} label="相談する" />
    </form>
  );
}

/** 相談で選ぶサブスクリプション。払い出したもののうち、見られるもの。 */
function SubscriptionChoice({
  admin,
  value,
  onChange,
  disabled,
}: {
  admin: boolean;
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
}) {
  const id = useId();
  const subscriptions = useSubscriptions();
  const choices = (subscriptions.data ?? []).filter(
    (item) => item.kind === "landing-zone" && item.landing_zone,
  );
  const unknown = subscriptions.data !== undefined && !choices.some((item) => item.id === value);

  // 選べないもの（見られない、払い出したものでない）を指定されたら、選ばないことにする。
  useEffect(() => {
    if (value && unknown) onChange("");
  }, [value, unknown, onChange]);

  if (choices.length === 0) return null;
  return (
    <div className="form__field">
      <label className="form__label" htmlFor={id}>
        サブスクリプション
        <span className="form__mark">任意</span>
      </label>
      <p className="form__help" id={`${id}-help`}>
        選ぶと、エージェントが、そのサブスクリプションの今の構成と状態（リソース、セキュリティ、準拠、費用）を読んで答えます。選ばないときは、Azure
        のリソースを読まずに答えます。
        {admin && "基盤管理者は、どのサブスクリプションも選べます。"}
      </p>
      <span className="form__input">
        <select
          id={id}
          value={value}
          disabled={disabled}
          aria-describedby={`${id}-help`}
          onChange={(event) => onChange(event.target.value)}
        >
          <option value="">選ばない</option>
          {choices.map((item) => (
            <option key={item.id} value={item.id}>
              {item.display_name}（{item.landing_zone}）
            </option>
          ))}
        </select>
      </span>
    </div>
  );
}

function QuestionField({
  label,
  help,
  value,
  onChange,
  disabled,
}: {
  label: string;
  help: string;
  value: string;
  onChange: (value: string) => void;
  disabled: boolean;
}) {
  const id = useId();
  return (
    <div className="form__field">
      <label className="form__label" htmlFor={id}>
        {label}
      </label>
      <p className="form__help" id={`${id}-help`}>
        {help}
      </p>
      <span className="form__input">
        <textarea
          id={id}
          rows={5}
          maxLength={4000}
          value={value}
          disabled={disabled}
          aria-describedby={`${id}-help`}
          onChange={(event) => onChange(event.target.value)}
        />
      </span>
    </div>
  );
}

/** 送るボタンと、使える量。使い切っていれば、送れない。 */
function Actions({
  busy,
  empty,
  label,
  children,
}: {
  busy: boolean;
  empty: boolean;
  label: string;
  children?: ReactNode;
}) {
  const usage = useAgentUsage();
  const exhausted = usage.data ? exhaustedOf(usage.data) : null;
  return (
    <>
      {usage.data && <UsageMeter usage={usage.data} />}
      <p className="steps__actions">
        <button type="submit" className="button" disabled={busy || empty || exhausted !== null}>
          <Send size={15} aria-hidden="true" />
          {busy ? "答えを待っています" : label}
        </button>
        {children}
      </p>
    </>
  );
}

type Answered = Conversation & { answered: number };

/**
 * 質問を送る。答えが出るまで（ツールで調べるので、1 分ほどかかることがある）、待っていることを出す。
 * 答えられなかったときは、その理由を出す。書いた質問は、消さない。
 */
function useAsking() {
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const ask = async (path: string, body: unknown): Promise<Answered | null> => {
    setBusy(true);
    setError(null);
    try {
      const answered = await post<Answered>(path, body);
      client.setQueryData(["agents", "conversation", answered.id], answered);
      return answered;
    } catch (failure) {
      setError(failure);
      return null;
    } finally {
      setBusy(false);
      // 答えられなくても、使った分は数える。
      await Promise.all([
        client.invalidateQueries({ queryKey: ["agents", "usage"] }),
        client.invalidateQueries({ queryKey: ["agents", "conversations"] }),
      ]);
    }
  };

  const status = busy ? (
    <p className="chat__waiting" role="status">
      <LoaderCircle size={16} aria-hidden="true" />
      答えを考えています。Azure や文書を調べるので、1 分ほどかかることがあります。
    </p>
  ) : error ? (
    <div role="alert">
      <Callout
        tone="danger"
        title={
          error instanceof ApiError && error.status === 429
            ? "使える量を使い切りました"
            : "答えられませんでした"
        }
      >
        <p>{error instanceof Error ? error.message : "少し待って、もう一度試してください。"}</p>
      </Callout>
    </div>
  ) : null;

  return { ask, busy, status };
}

// --- 使える量 --------------------------------------------------------------

/** 使い切った枠。なければ null。 */
function exhaustedOf(usage: AgentUsage) {
  if (!usage.limited) return null;
  return usage.windows.find((window) => window.percent >= 100) ?? null;
}

function windowName(window: AgentUsage["windows"][number]) {
  return window.key === "weekly" ? "週の枠（7 日）" : `${window.hours} 時間の枠`;
}

/** 2 つの枠の、使った割合と、戻る時刻（FR-AGT-13）。基盤管理者には、上限がないことを出す。 */
function UsageMeter({ usage }: { usage: AgentUsage }) {
  if (!usage.limited) {
    return (
      <p className="usage usage--free">
        <span className="usage__title">使える量</span>
        上限なし（基盤管理者）。使った分は、利用状況に数えます。
      </p>
    );
  }
  const exhausted = exhaustedOf(usage);
  const most = Math.max(...usage.windows.map((window) => window.percent));
  return (
    <div className="usage">
      <p className="usage__title">使える量</p>
      <ul className="usage__windows">
        {usage.windows.map((window) => (
          <li key={window.key} data-tone={tone(window.percent, usage.warn)}>
            <span className="usage__name">{windowName(window)}</span>
            <div
              className="meter"
              role="progressbar"
              aria-label={windowName(window)}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={window.percent}
              aria-valuetext={`${window.percent}% を使った`}
            >
              <span style={{ width: `${window.percent}%` }} />
            </div>
            <span className="usage__text">
              {window.percent}% を使いました
              {window.resets && <>・{when(window.resets)} に戻ります</>}
            </span>
          </li>
        ))}
      </ul>
      {exhausted ? (
        <Callout tone="danger" title="使える量を使い切りました">
          <p>
            {exhausted.resets && <>{when(exhausted.resets)} に戻ります。</>}
            それまでは、質問できません。急ぐときは、
            <Link to="/requests/new/inquiry">基盤管理者に問い合わせ</Link>
            てください。
          </p>
        </Callout>
      ) : (
        most >= usage.warn && (
          <Callout tone="warn" title={`使える量の ${usage.warn}% を超えました`}>
            <p>使い切ると、枠が戻るまで質問できません。聞きたいことを、まとめて聞いてください。</p>
          </Callout>
        )
      )}
    </div>
  );
}

function tone(percent: number, warn: number) {
  if (percent >= 100) return "danger";
  return percent >= warn ? "warn" : "ok";
}

// --- 履歴 ------------------------------------------------------------------

function History({ agent }: { agent: AgentKind }) {
  const id = useId();
  const found = useConversations(agent);
  return (
    <section className="entry" aria-labelledby={id}>
      <h2 className="entry__title" id={id}>
        これまでの{agent === "investigate" ? "調査" : "相談"}
      </h2>
      <p className="entry__note">
        {AGENTS[agent].title}の、新しい順に 50 件。60 日たったものは、読めますが、続けられません。
      </p>
      <div className="entry__body">
        {found.isPending ? (
          <Loading label="履歴を読み込んでいます" rows={2} />
        ) : found.isError ? (
          <ErrorState error={found.error} onRetry={() => found.refetch()} />
        ) : found.data.length === 0 ? (
          <Empty title="まだありません" />
        ) : (
          <ul className="linklist">
            {found.data.map((item) => (
              <li key={item.id}>
                <Link to={pathOf(agent, item.id)}>{item.title}</Link>
                <span className="linklist__meta">
                  {when(item.updated)}・{item.turns} 回
                  {item.subscription && `・${item.subscription.display_name}`}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

// --- 1 つの相談 ------------------------------------------------------------

/** 1 つの相談。質問と回答を順に並べ、最後に、続けて聞く欄を置く。 */
export function ConversationPage() {
  const { id } = useParams();
  const conversation = useConversation(id);
  if (conversation.isPending) return <Loading label="相談を読み込んでいます" />;
  if (conversation.isError) {
    return <ErrorState error={conversation.error} onRetry={() => conversation.refetch()} />;
  }
  return <ConversationView conversation={conversation.data} />;
}

function ConversationView({ conversation }: { conversation: Conversation }) {
  const { agent, subscription, mine } = conversation;
  const [answered, setAnswered] = useState<number | null>(null);

  // 続けて聞いた答えが出たら、そこへ移る（読み上げも、そこから）。
  useEffect(() => {
    if (answered === null) return;
    const found = document.getElementById(`turn-${answered}`);
    found?.focus();
    found?.scrollIntoView({ block: "start" });
  }, [answered]);

  return (
    <>
      <p className="crumbs">
        {agent === "investigate" ? (
          <>
            <Link to="/admin">管理</Link> › <Link to="/admin/investigate">調査</Link>
          </>
        ) : (
          <>
            <Link to="/consult">相談</Link> › <Link to={homeOf(agent)}>{AGENTS[agent].title}</Link>
          </>
        )}
      </p>
      <article className="entry">
        <h1 className="entry__title">{conversation.title}</h1>
        <p className="entry__note">
          {AGENTS[agent].title}・{when(conversation.at)} に始めた
          {subscription && `・${subscription.display_name}（${subscription.landing_zone}）について`}
          {!mine && `・${conversation.who} さんの相談`}
        </p>
        <div className="entry__body">
          <ol className="chat">
            {conversation.turns.map((turn) => (
              <TurnView key={turn.number} turn={turn} conversation={conversation} />
            ))}
          </ol>
          {conversation.can_continue ? (
            <FollowUp conversation={conversation} onAnswered={setAnswered} />
          ) : (
            <Closed conversation={conversation} />
          )}
        </div>
      </article>
    </>
  );
}

function Closed({ conversation }: { conversation: Conversation }) {
  if (!conversation.mine) {
    return <p className="entry__note">ほかの人の相談なので、読むだけです。</p>;
  }
  return (
    <Callout title="この相談は、続けられません">
      <p>
        長くなったか、60 日たちました。続きは、新しい相談で聞いてください。
        <Link to={homeOf(conversation.agent)}>新しい相談を始める</Link>
      </p>
    </Callout>
  );
}

function FollowUp({
  conversation,
  onAnswered,
}: {
  conversation: Conversation;
  onAnswered: (number: number) => void;
}) {
  const [question, setQuestion] = useState("");
  const asking = useAsking();

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const answered = await asking.ask(
      `/api/agents/conversations/${encodeURIComponent(conversation.id)}/questions`,
      { question },
    );
    if (answered) {
      setQuestion("");
      onAnswered(answered.answered);
    }
  };

  return (
    <form className="form chat__follow" onSubmit={submit} noValidate>
      <QuestionField
        label="続けて聞く"
        help="前の回答を踏まえて答えます。別の話題は、新しい相談にすると、費用が抑えられます。"
        value={question}
        onChange={setQuestion}
        disabled={asking.busy}
      />
      {asking.status}
      <Actions busy={asking.busy} empty={!question.trim()} label="聞く">
        <Link className="button button--ghost" to={homeOf(conversation.agent)}>
          <MessageSquarePlus size={15} aria-hidden="true" />
          新しい相談
        </Link>
      </Actions>
    </form>
  );
}

function TurnView({ turn, conversation }: { turn: Turn; conversation: Conversation }) {
  return (
    <li className="chat__turn">
      <div className="chat__question">
        <p className="chat__who">{conversation.mine ? "あなた" : conversation.who}</p>
        <p className="quote">{turn.question}</p>
      </div>
      <section
        className="chat__answer"
        id={`turn-${turn.number}`}
        tabIndex={-1}
        aria-label={`${turn.number} 回目の回答`}
      >
        <p className="chat__who">
          エージェント
          {turn.blocked && <Badge tone="warn">答えられない質問</Badge>}
        </p>
        <div className="prose chat__text">
          <AnswerText markdown={turn.answer} />
        </div>
        {turn.proposal && <ProposalCard proposal={turn.proposal} mine={conversation.mine} />}
        <p className="chat__meta">
          <Wrench size={13} aria-hidden="true" />
          {toolsNote(turn.tools)}・{when(turn.at)}・{turn.seconds} 秒
        </p>
        {conversation.mine && !turn.blocked ? (
          <Feedback conversation={conversation} turn={turn} />
        ) : (
          turn.feedback && (
            <p className="chat__meta">
              評価: {turn.feedback === "good" ? "役に立った" : "役に立たなかった"}
            </p>
          )
        )}
      </section>
    </li>
  );
}

/** 回答の本文（Markdown）。文書へのリンクはポータルの中で、ほかは新しいタブで開く。 */
function AnswerText({ markdown }: { markdown: string }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        a({ href = "", children }) {
          if (href.startsWith("/")) return <Link to={href}>{children}</Link>;
          return (
            <a href={href} target="_blank" rel="noreferrer">
              {children}
            </a>
          );
        },
        table({ children }) {
          return <Table>{children}</Table>;
        },
      }}
    >
      {markdown}
    </ReactMarkdown>
  );
}

const SERVERS: Record<string, string> = { azure: "Azure", learn: "Microsoft Learn" };

/** ポータルのツールの呼び名。読んだ画面の名前に合わせる。 */
const FUNCTIONS: Record<string, string> = {
  platform_overview: "基盤の概要",
  search_docs: "文書",
  read_doc: "文書",
  my_requests: "申請",
  request_detail: "申請",
  my_subscriptions: "サブスクリプション",
  subscription_posture: "サブスクリプションの状態",
  subscription_costs: "費用",
  landing_zone_definition: "払い出しの定義",
  ledger: "台帳",
  notices: "お知らせ",
  ip_addresses: "IP アドレス",
  cost_allocation: "基盤の費用の配賦",
  submit_proposal: "推奨の構成",
  platform_settings: "基盤の設定",
  platform_security: "基盤全体の推奨事項",
  query_logs: "ログ",
  pipeline_runs: "パイプライン",
  platform_events: "ポータルの出来事",
};

/** 使ったツールを、読んだものごとにまとめる（Azure 3 回、文書 1 回）。 */
function toolsNote(tools: ToolUse[]) {
  if (tools.length === 0) return "ツールは使っていません";
  const counted = new Map<string, { calls: number; failed: number }>();
  for (const tool of tools) {
    const label =
      tool.server === "portal"
        ? (FUNCTIONS[tool.name] ?? tool.name)
        : (SERVERS[tool.server] ?? tool.server);
    const item = counted.get(label) ?? { calls: 0, failed: 0 };
    item.calls += 1;
    if (tool.failed) item.failed += 1;
    counted.set(label, item);
  }
  const parts = Array.from(
    counted,
    ([label, { calls, failed }]) => `${label} ${calls} 回${failed ? `（うち失敗 ${failed}）` : ""}`,
  );
  return `調べたもの: ${parts.join("、")}`;
}

function Feedback({ conversation, turn }: { conversation: Conversation; turn: Turn }) {
  const client = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const rate = async (rating: "good" | "bad") => {
    setBusy(true);
    setError("");
    try {
      await post(
        `/api/agents/conversations/${encodeURIComponent(conversation.id)}/turns/${turn.number}/feedback`,
        { rating },
      );
      client.setQueryData<Conversation>(["agents", "conversation", conversation.id], (current) =>
        current
          ? {
              ...current,
              turns: current.turns.map((item) =>
                item.number === turn.number ? { ...item, feedback: rating } : item,
              ),
            }
          : current,
      );
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "付けられませんでした。");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="chat__feedback">
      <span className="chat__meta">この回答は:</span>
      <button
        type="button"
        className="button button--ghost"
        aria-pressed={turn.feedback === "good"}
        disabled={busy}
        onClick={() => rate("good")}
      >
        <ThumbsUp size={15} aria-hidden="true" />
        役に立った
      </button>
      <button
        type="button"
        className="button button--ghost"
        aria-pressed={turn.feedback === "bad"}
        disabled={busy}
        onClick={() => rate("bad")}
      >
        <ThumbsDown size={15} aria-hidden="true" />
        役に立たなかった
      </button>
      {error && (
        <span className="form__error" role="alert">
          {error}
        </span>
      )}
    </div>
  );
}

// --- 推奨の構成 ------------------------------------------------------------

const GROUPS: Record<string, string> = {
  corp: "corp（社内向け。ハブにつながる）",
  online: "online（インターネット向け）",
  sandbox: "sandbox（試すための場所）",
};

/** 推奨の構成（FR-AGT-09）。本人には、払い出しの申請を始めるボタンを出す。 */
function ProposalCard({ proposal, mine }: { proposal: Proposal; mine: boolean }) {
  const id = useId();
  return (
    <section className="proposal" aria-labelledby={id}>
      <h3 className="proposal__title" id={id}>
        推奨の構成: {proposal.display_name}
      </h3>
      <p>{proposal.summary}</p>
      <dl className="proposal__facts">
        <dt>払い出し先</dt>
        <dd>
          {GROUPS[proposal.management_group] ?? proposal.management_group}
          {proposal.management_group_reason && (
            <span className="proposal__why">{proposal.management_group_reason}</span>
          )}
        </dd>
        <dt>種類</dt>
        <dd>{proposal.workload === "Production" ? "本番" : "開発と検証"}</dd>
        <dt>VNet</dt>
        <dd>
          {proposal.vnet_size === null
            ? "置かない"
            : `/${proposal.vnet_size}（${proposal.region}）`}
        </dd>
        <dt>月額の概算</dt>
        <dd>
          {count(proposal.monthly_yen)}{" "}
          円（使うサービスの合計。小売価格、税抜き。基盤の費用の配賦は含まない）
        </dd>
      </dl>
      {proposal.subnets.length > 0 && (
        <>
          <h4>サブネット</h4>
          <table className="plain stack" aria-label="サブネット">
            <thead>
              <tr>
                <th scope="col">名前</th>
                <th scope="col">大きさ</th>
                <th scope="col">置くもの</th>
              </tr>
            </thead>
            <tbody>
              {proposal.subnets.map((subnet) => (
                <tr key={subnet.name}>
                  <th scope="row">{subnet.name}</th>
                  <td data-label="大きさ">/{subnet.size}</td>
                  <td data-label="置くもの">{subnet.purpose}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {proposal.services.length > 0 && (
        <>
          <h4>使うサービス</h4>
          <table className="plain stack" aria-label="使うサービス">
            <thead>
              <tr>
                <th scope="col">サービス</th>
                <th scope="col">SKU</th>
                <th scope="col" className="num">
                  月額
                </th>
                <th scope="col">理由</th>
              </tr>
            </thead>
            <tbody>
              {proposal.services.map((service) => (
                <tr key={`${service.name} ${service.sku}`}>
                  <th scope="row" className="plain__wrap">
                    {service.name}
                  </th>
                  <td data-label="SKU">{service.sku}</td>
                  <td data-label="月額" className="num">
                    {service.monthly_yen === undefined ? "—" : `${count(service.monthly_yen)} 円`}
                  </td>
                  <td data-label="理由">{service.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      <Items title="守る必要のある基盤の決まり" items={proposal.rules} />
      <Items title="決まっていないこと" items={proposal.open_questions} />
      {proposal.references.length > 0 && (
        <>
          <h4>根拠の文書</h4>
          <ul>
            {proposal.references.map((reference) => (
              <li key={reference.url}>
                <a href={reference.url} target="_blank" rel="noreferrer">
                  {reference.title}
                  <ArrowUpRight size={13} aria-hidden="true" />
                </a>
              </li>
            ))}
          </ul>
        </>
      )}
      {mine && (
        <>
          <p className="steps__actions">
            <Link className="button" to={`/requests/new/subscription?proposal=${proposal.id}`}>
              <FilePlus2 size={15} aria-hidden="true" />
              この構成で払い出しを申請する
            </Link>
          </p>
          <p className="form__help">
            申請のフォームに、この構成を入れておきます。出す前に、内容を確かめて直せます。申請は、ほかの申請と同じく、基盤管理者が承認します。
          </p>
        </>
      )}
    </section>
  );
}

function Items({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <>
      <h4>{title}</h4>
      <ul>
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </>
  );
}
