// 申請 1 件。進み具合、変わるところ、理由、検査。
// 基盤管理者は、ここで承認するか、差し戻す。申請した人は、決まる前なら、取り下げられる。
// アカウントの作成は、承認のあと、申請した人がここで受け取る（はじめのパスワードを 1 回だけ出す）。
import { useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, Check, CircleDashed, Copy, KeyRound, Undo2, X } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import {
  ApiError,
  type Check as CheckRun,
  post,
  type Received,
  type RequestItem,
  type RequestState,
  type Session,
  useRequest,
} from "../api";
import { Badge } from "../components/Badge";
import { Callout } from "../components/Callout";
import { Confirm } from "../components/Confirm";
import { Empty, ErrorState, Loading } from "../components/States";
import { EstimateTable } from "./RequestPurchase";
import { nameOf, RequestBadge, when } from "./Requests";

/** まだ決まっていない（承認も、差し戻しも、取り下げも、されていない）状態。 */
const UNDECIDED: RequestState[] = ["checking", "check_failed", "waiting"];

export function RequestDetail({ session }: { session: Session }) {
  const { id } = useParams();
  const request = useRequest(id);
  const client = useQueryClient();
  // 受け取ったアカウント。この画面にいる間だけ持つ（読み込み直すと、消える）。
  const [received, setReceived] = useState<{ upn: string; password: string } | null>(null);

  // 適用が終わったら、サブスクリプションを読み直す（権限や、新しい払い出しが、変わっている）。
  const state = request.data?.state;
  const before = useRef(state);
  useEffect(() => {
    if (before.current && before.current !== state) {
      client.invalidateQueries({ queryKey: ["requests"], exact: true });
      if (state === "done") client.invalidateQueries({ queryKey: ["subscriptions"] });
    }
    before.current = state;
  }, [state, client]);

  if (request.isPending) return <Loading label="申請を読み込んでいます" />;
  if (request.isError) {
    if (request.error instanceof ApiError && request.error.status === 404) {
      return (
        <Empty title="申請が見つかりません">
          <p>番号が違うか、あなたの申請ではありません。</p>
          <p>
            <Link className="button" to="/requests">
              申請の一覧へ
            </Link>
          </p>
        </Empty>
      );
    }
    return <ErrorState error={request.error} onRetry={() => request.refetch()} />;
  }

  const item = request.data;
  const account = item.kind === "account";
  const changed = (next: RequestItem) => {
    client.setQueryData(["requests", next.id], next);
    client.invalidateQueries({ queryKey: ["requests"], exact: true });
  };
  const receive = async () => {
    // パスワードは、問い合わせの結果（キャッシュ）には入れない。
    const { password, ...next } = await post<Received>(`/api/requests/${item.id}/account`, {});
    setReceived({ upn: upnOf(next), password });
    changed(next);
  };
  return (
    <>
      <p className="crumbs">
        <Link to="/requests">申請</Link> › <span className="mono">{item.id}</span>
      </p>
      <article className="entry">
        <h1 className="entry__title">{nameOf(item)}</h1>
        <div className="entry__body">
          <dl className="kv">
            <dt>状態</dt>
            <dd>
              <RequestBadge state={item.state} />
            </dd>
            <dt>番号</dt>
            <dd className="mono">{item.id}</dd>
            <dt>{item.kind === "inquiry" ? "聞いた人" : "申請した人"}</dt>
            <dd>
              {item.who}
              {item.mine && "（あなた）"} ・ {when(item.at)}
            </dd>
            {item.landing_zone && (
              <>
                <dt>対象</dt>
                <dd>
                  {item.display_name} <span className="mono">{item.landing_zone}</span>
                </dd>
              </>
            )}
            {item.team && (
              <>
                <dt>{account ? "入るチーム" : "対象"}</dt>
                <dd>
                  <Link to={`/teams/${item.team}`}>
                    {account ? item.team : item.display_name || item.team}
                  </Link>{" "}
                  {!account && <span className="mono">{item.team}</span>}
                </dd>
              </>
            )}
            {item.platform && (
              <>
                <dt>対象</dt>
                <dd>基盤の設定</dd>
              </>
            )}
          </dl>
          {item.kind !== "inquiry" && <Track item={item} />}
          {received ? (
            <Password {...received} />
          ) : (
            <Guide item={item} admin={session.user.admin} onReceive={receive} />
          )}
          <Actions item={item} admin={session.user.admin} onChanged={changed} />
        </div>
      </article>

      {item.kind === "inquiry" ? (
        <Question item={item} admin={session.user.admin} onChanged={changed} />
      ) : (
        <>
          <Changes item={item} />
          {item.kind === "purchase" && <Purchase item={item} />}
          <section className="entry" aria-labelledby="reason-title">
            <h2 className="entry__title" id="reason-title">
              申請の理由
            </h2>
            <div className="entry__body">
              <p className="quote">{item.reason}</p>
            </div>
          </section>
          <Checks item={item} />
        </>
      )}
    </>
  );
}

// --- 進み具合 --------------------------------------------------------------

/** 進み具合の段と、状態ごとの位置。`at` は、進んでいるところ（その前は、済んでいる）。 */
type Steps = {
  steps: string[];
  at: Partial<Record<RequestState, { at: number; failed?: boolean }>>;
};

/** PR にする申請。 */
const PULL: Steps = {
  steps: ["提出", "検査", "承認", "適用", "完了"],
  at: {
    checking: { at: 1 },
    check_failed: { at: 1, failed: true },
    waiting: { at: 2 },
    applying: { at: 3 },
    apply_failed: { at: 3, failed: true },
    done: { at: 5 },
  },
};

const TRACKS: Record<string, Steps> = {
  // アカウントの作成は、PR にしない。承認のあと、申請した人が受け取る。
  account: {
    steps: ["提出", "承認", "受け取り", "完了"],
    at: {
      waiting: { at: 1 },
      ready: { at: 2 },
      apply_failed: { at: 2, failed: true },
      done: { at: 4 },
    },
  },
};

function Track({ item }: { item: RequestItem }) {
  const track = TRACKS[item.kind] ?? PULL;
  const position = track.at[item.state];
  // 差し戻し、取り下げで終わったものには、出さない。
  if (!position) return null;
  return (
    <ol className="track" aria-label="申請の進み具合">
      {track.steps.map((label, index) => {
        const step =
          index < position.at
            ? "done"
            : index > position.at
              ? "todo"
              : position.failed
                ? "failed"
                : "current";
        return (
          <li key={label} data-state={step} aria-current={step === "current" ? "step" : undefined}>
            <span className="track__mark" aria-hidden="true">
              {step === "done" ? (
                <Check size={13} />
              ) : step === "failed" ? (
                <X size={13} />
              ) : (
                index + 1
              )}
            </span>
            <span className="track__label">
              {label}
              <span className="visually-hidden">
                {step === "done"
                  ? "（済み）"
                  : step === "current"
                    ? "（いま）"
                    : step === "failed"
                      ? "（失敗）"
                      : ""}
              </span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** いまの状態と、次に起きること。 */
function Guide({
  item,
  admin,
  onReceive,
}: {
  item: RequestItem;
  admin: boolean;
  onReceive: () => Promise<void>;
}) {
  if (item.kind === "account" && ACCOUNT_STATES.includes(item.state)) {
    return <AccountGuide item={item} admin={admin} onReceive={onReceive} />;
  }
  const github = item.url && (
    <a href={item.url} target="_blank" rel="noreferrer">
      GitHub で見る
      <ArrowUpRight size={13} aria-hidden="true" />
    </a>
  );
  switch (item.state) {
    case "checking":
      return (
        <Callout title="検査が動いています">
          <p>
            数分で終わります。検査に通ると、基盤管理者の承認を待ちます。この画面は、自動で変わります。
          </p>
        </Callout>
      );
    case "check_failed":
      return (
        <Callout tone="danger" title="検査に通りませんでした">
          <p>
            {admin
              ? "下の「検査」から、原因を確かめられます。差し戻すと、申請した人が、直して出し直せます。"
              : "このままでは、承認されません。取り下げて、内容を直してから、出し直してください。わからないときは、問い合わせてください。"}
          </p>
        </Callout>
      );
    case "waiting":
      return (
        <Callout tone={admin ? "warn" : "info"} title="承認を待っています">
          <p>
            {admin
              ? "検査に通りました。変わるところと理由を確かめて、承認するか、差し戻してください。承認すると、すぐに適用が始まります。"
              : "検査に通りました。基盤管理者が承認すると、適用が始まります。"}
          </p>
        </Callout>
      );
    case "applying":
      return (
        <Callout title={item.team ? "Entra ID に適用しています" : "Azure に適用しています"}>
          <p>
            {item.decided_by} が承認しました。
            {item.platform
              ? "基盤のパイプラインが、適用しています。変わるところが多いと、30 分ほどかかります。"
              : item.team
                ? "払い出しのパイプラインが、チームのグループとアプリの登録を作っています。数分かかります。"
                : "払い出しのパイプラインが、適用しています。数分から十数分かかります。"}
          </p>
        </Callout>
      );
    case "done":
      return (
        <Callout title="適用が終わりました">
          <p>
            {item.decided_by} が承認し、
            {item.platform
              ? "基盤の設定が変わりました。基盤がデプロイされていれば、Azure にも適用されています（されていなければ、次のデプロイで反映されます）。"
              : item.team
                ? "Entra ID に適用されました。チームの画面で確かめられます。"
                : "Azure に適用されました。"}
            {admin && github}
          </p>
        </Callout>
      );
    case "apply_failed":
      return (
        <Callout tone="danger" title="適用の途中で、失敗しました">
          <p>
            {admin ? (
              <>
                失敗した実行を確かめ、原因を直してから、GitHub
                でやり直してください。やり直しが通ると、この申請は完了になります。手順は{" "}
                <Link to="/docs/OPS-003">日々の運用の手順</Link> にあります。{github}
              </>
            ) : (
              "基盤管理者が、原因を確かめます。申請を出し直す必要は、ありません。"
            )}
          </p>
        </Callout>
      );
    case "rejected":
      return (
        <Callout tone="warn" title="差し戻されました">
          <p className="quote">{item.note}</p>
          <p>
            {item.decided_by && <>{item.decided_by} ・ </>}
            {item.decided_at && when(item.decided_at)}
          </p>
          {item.mine && (
            <p>
              内容を直して、<Link to="/requests/new">もう一度、申請</Link>できます。
            </p>
          )}
        </Callout>
      );
    case "withdrawn":
      return <Callout title="取り下げました" />;
    case "not_sent":
      return (
        <Callout tone="danger" title="GitHub に出せませんでした">
          <p>
            申請は、進んでいません。少し待って、同じ内容で、もう一度、申請してください。続くときは、基盤管理者に知らせてください。
          </p>
        </Callout>
      );
    default:
      return null;
  }
}

/** アカウントの作成の申請で、書き分ける状態。差し戻し、取り下げは、ほかの申請と同じ。 */
const ACCOUNT_STATES: RequestState[] = ["waiting", "ready", "done", "apply_failed"];

/** アカウントの作成の、いまの状態と、次に起きること。 */
function AccountGuide({
  item,
  admin,
  onReceive,
}: {
  item: RequestItem;
  admin: boolean;
  onReceive: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const team = <Link to={`/teams/${item.team}`}>チームの画面</Link>;
  const receive = async () => {
    setBusy(true);
    setError("");
    try {
      await onReceive();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "受け取れませんでした。");
      setBusy(false);
    }
  };
  switch (item.state) {
    case "waiting":
      return (
        <Callout tone={admin ? "warn" : "info"} title="承認を待っています">
          <p>
            {admin
              ? "作る人と理由を確かめて、承認するか、差し戻してください。"
              : "基盤管理者が承認すると、この画面で、アカウントを受け取れます。"}
          </p>
        </Callout>
      );
    case "ready":
      if (!item.mine) {
        return (
          <Callout title="受け取りを待っています">
            <p>
              {item.decided_by}{" "}
              が承認しました。申請した人が、この画面でアカウントを作り、はじめのパスワードを受け取ります。
            </p>
          </Callout>
        );
      }
      return (
        <Callout tone="warn" title="アカウントを受け取れます">
          <p>
            {item.decided_by} が承認しました。押すと、アカウントを作り、はじめのパスワードを 1
            回だけ出します。あとから出し直すことはできないので、本人に渡せるときに押してください。
          </p>
          <p>
            <button type="button" className="button" disabled={busy} onClick={receive}>
              <KeyRound size={15} aria-hidden="true" />
              {busy ? "作っています" : "アカウントを作って、パスワードを受け取る"}
            </button>
          </p>
          {error && (
            <p role="alert" className="form__error">
              {error}
            </p>
          )}
        </Callout>
      );
    case "done":
      return (
        <Callout title="アカウントを作りました">
          <p>
            パスワードは、受け取ったときに 1 回だけ出しました。忘れたときは、問い合わせてください。
          </p>
          <p>
            {item.joined ? (
              <>チームに入れました。{team}で確かめられます。</>
            ) : (
              <>チームには、まだ入っていません。{team}から、メンバーに足してください。</>
            )}
          </p>
        </Callout>
      );
    case "apply_failed":
      return (
        <Callout tone="danger" title="アカウントを作れませんでした">
          <p>{item.note}</p>
        </Callout>
      );
    default:
      return null;
  }
}

/** 受け取ったアカウント。この画面を離れると、パスワードは二度と出ない。 */
function Password({ upn, password }: { upn: string; password: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    // 閉じる、読み込み直す前に、確かめる。
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);
  const copy = async () => {
    await navigator.clipboard.writeText(password);
    setCopied(true);
  };
  return (
    <Callout tone="warn" title="はじめのパスワード（この画面を離れると、二度と出ません）">
      <dl className="kv">
        <dt>サインインの名前</dt>
        <dd className="mono">{upn}</dd>
        <dt>パスワード</dt>
        <dd className="mono">{password}</dd>
      </dl>
      <p>
        本人に、直接か、別々の経路で渡してください（チャットやメールに、サインインの名前と一緒に残さない）。本人は、はじめのサインインで、パスワードを変えます。
      </p>
      <p>
        <button type="button" className="button button--ghost" onClick={copy}>
          <Copy size={15} aria-hidden="true" />
          {copied ? "コピーしました" : "パスワードをコピー"}
        </button>
      </p>
    </Callout>
  );
}

/** アカウントの申請の、作るサインインの名前。 */
function upnOf(item: RequestItem) {
  return item.changes.find((change) => change.label === "サインインの名前")?.after ?? "";
}

// --- 決める ----------------------------------------------------------------

type Deciding = "approve" | "reject" | "withdraw" | null;

function Actions({
  item,
  admin,
  onChanged,
}: {
  item: RequestItem;
  admin: boolean;
  onChanged: (item: RequestItem) => void;
}) {
  const [asking, setAsking] = useState<Deciding>(null);
  const [note, setNote] = useState("");
  if (!UNDECIDED.includes(item.state)) return null;

  const decide = async (action: Exclude<Deciding, null>, body: Record<string, string> = {}) => {
    onChanged(await post<RequestItem>(`/api/requests/${item.id}/${action}`, body));
    setAsking(null);
  };
  const close = () => setAsking(null);

  return (
    <>
      <p className="steps__actions">
        {admin && (
          <>
            <button
              type="button"
              className="button"
              disabled={item.state !== "waiting"}
              onClick={() => setAsking("approve")}
            >
              <Check size={15} aria-hidden="true" />
              承認する
            </button>
            <button
              type="button"
              className="button button--danger"
              onClick={() => setAsking("reject")}
            >
              <Undo2 size={15} aria-hidden="true" />
              差し戻す
            </button>
          </>
        )}
        {item.mine && (
          <button
            type="button"
            className="button button--ghost"
            onClick={() => setAsking("withdraw")}
          >
            取り下げる
          </button>
        )}
      </p>
      {admin && item.state !== "waiting" && (
        <p className="entry__note">承認できるのは、検査に通った申請だけです。</p>
      )}

      {asking === "approve" && (
        <Confirm
          title="この申請を承認しますか"
          submit="承認する"
          busyLabel="承認しています"
          onSubmit={() => decide("approve")}
          onClose={close}
        >
          {item.kind === "account" ? (
            <p>
              承認すると、申請した人が、アカウントを受け取れるようになります（はじめのパスワードは、申請した人だけに出ます）。承認した人として、あなたの名前が記録に残ります。
            </p>
          ) : (
            <p>
              承認すると、この変更が <span className="mono">main</span> に入り、
              {item.platform ? "基盤" : "払い出し"}
              のパイプラインが、Azure に適用します。承認した人として、あなたの名前が記録に残ります。
            </p>
          )}
          {item.kind === "purchase" && (
            <p>
              <strong>予約を買います。取り消せません。</strong>
              買う直前に、Azure の見積もりが上限を超えていれば、買わずに止まります。
            </p>
          )}
        </Confirm>
      )}
      {asking === "reject" && (
        <Confirm
          title="この申請を差し戻しますか"
          submit="差し戻す"
          busyLabel="差し戻しています"
          danger
          ready={note.trim().length >= 5}
          onSubmit={() => decide("reject", { note })}
          onClose={close}
        >
          <p>差し戻すと、この申請は終わります。申請した人は、直して、出し直せます。</p>
          <label className="dialog__field">
            差し戻す理由（申請した人に見えます）
            <span className="form__input">
              <textarea rows={3} value={note} onChange={(event) => setNote(event.target.value)} />
            </span>
          </label>
        </Confirm>
      )}
      {asking === "withdraw" && (
        <Confirm
          title="この申請を取り下げますか"
          submit="取り下げる"
          busyLabel="取り下げています"
          danger
          onSubmit={() => decide("withdraw")}
          onClose={close}
        >
          <p>取り下げると、この申請は終わります。あとから、同じ内容で出し直せます。</p>
        </Confirm>
      )}
    </>
  );
}

// --- 中身 ------------------------------------------------------------------

function Changes({ item }: { item: RequestItem }) {
  return (
    <section className="entry" aria-labelledby="changes-title">
      <h2 className="entry__title" id="changes-title">
        変わるところ
      </h2>
      <p className="entry__note">
        {item.kind === "account"
          ? "作る人（名前は、ポータルの記録にだけ置き、リポジトリには出しません）"
          : "定義のうち、この申請で変わる項目"}
      </p>
      <div className="entry__body">
        <table className="plain stack" aria-label="変わるところ">
          <thead>
            <tr>
              <th scope="col">項目</th>
              <th scope="col">いま</th>
              <th scope="col">申請の内容</th>
            </tr>
          </thead>
          <tbody>
            {item.changes.map((change) => (
              <tr key={`${change.label} ${change.before} ${change.after}`}>
                <th scope="row" className="plain__wrap">
                  {change.label}
                </th>
                <td data-label="いま" className="diff diff--before">
                  {change.before || <span className="diff__none">（なし）</span>}
                </td>
                <td data-label="申請の内容" className="diff diff--after">
                  {change.after || <span className="diff__none">（外す）</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** 予約の購入の申請の、受け付けたときの概算。 */
function Purchase({ item }: { item: RequestItem }) {
  return (
    <section className="entry" aria-labelledby="estimate-title">
      <h2 className="entry__title" id="estimate-title">
        概算
      </h2>
      <p className="entry__note">
        受け付けたときの、小売価格からの概算（期間の全体の総額）。買う直前に、Azure
        の見積もりで上限と比べ直します。
      </p>
      <div className="entry__body">
        {item.estimate ? (
          <EstimateTable estimate={item.estimate} />
        ) : (
          <p>
            受け付けたときには、概算を出せませんでした。承認の前の検査（plan）が、金額を確かめます。
          </p>
        )}
      </div>
    </section>
  );
}

const CHECKS = {
  running: { label: "実行中", tone: "info", icon: CircleDashed },
  passed: { label: "合格", tone: "ok", icon: Check },
  failed: { label: "失敗", tone: "danger", icon: X },
} as const;

function Checks({ item }: { item: RequestItem }) {
  if (item.checks.length === 0) return null;
  return (
    <section className="entry" aria-labelledby="checks-title">
      <h2 className="entry__title" id="checks-title">
        検査
      </h2>
      <p className="entry__note">
        設定の検証と、Azure に何が起きるかの確認（plan）。
        {item.url && (
          <a href={item.url} target="_blank" rel="noreferrer">
            GitHub の PR
            <ArrowUpRight size={13} aria-hidden="true" />
          </a>
        )}
      </p>
      <div className="entry__body">
        <ul className="checks">
          {item.checks.map((check) => (
            <CheckRow key={check.name} check={check} />
          ))}
        </ul>
      </div>
    </section>
  );
}

function CheckRow({ check }: { check: CheckRun }) {
  const { label, tone, icon } = CHECKS[check.state];
  return (
    <li>
      <Badge tone={tone} icon={icon}>
        {label}
      </Badge>
      <span className="checks__name">{check.name}</span>
      {check.url && (
        <a href={check.url} target="_blank" rel="noreferrer">
          ログ
          <ArrowUpRight size={13} aria-hidden="true" />
        </a>
      )}
    </li>
  );
}

// --- 問い合わせ ------------------------------------------------------------

function Question({
  item,
  admin,
  onChanged,
}: {
  item: RequestItem;
  admin: boolean;
  onChanged: (item: RequestItem) => void;
}) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const answer = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onChanged(await post<RequestItem>(`/api/requests/${item.id}/answer`, { note }));
    } catch (failure) {
      const problems = failure instanceof ApiError ? failure.problems : [];
      setError(
        problems.map((problem) => problem.message).join(" / ") ||
          (failure instanceof Error ? failure.message : "送れませんでした。"),
      );
    }
    setBusy(false);
  };

  return (
    <>
      <section className="entry" aria-labelledby="question-title">
        <h2 className="entry__title" id="question-title">
          内容
        </h2>
        <div className="entry__body">
          <p className="quote">{item.reason}</p>
        </div>
      </section>
      <section className="entry" aria-labelledby="answer-title">
        <h2 className="entry__title" id="answer-title">
          基盤管理者の答え
        </h2>
        <div className="entry__body">
          {item.note ? (
            <>
              <p className="quote">{item.note}</p>
              <p className="entry__note">
                {item.decided_by} ・ {item.decided_at && when(item.decided_at)}
              </p>
            </>
          ) : admin ? (
            <form className="form" onSubmit={answer} noValidate>
              <div className="form__field">
                <label className="form__label" htmlFor="answer">
                  答え
                </label>
                <span className="form__input">
                  <textarea
                    id="answer"
                    rows={4}
                    value={note}
                    onChange={(event) => setNote(event.target.value)}
                  />
                </span>
                {error && (
                  <p role="alert" className="form__error">
                    {error}
                  </p>
                )}
              </div>
              <p className="steps__actions">
                <button type="submit" className="button" disabled={busy || note.trim().length < 5}>
                  {busy ? "送っています" : "答える"}
                </button>
              </p>
            </form>
          ) : (
            <p>まだ、答えていません。答えると、ここに出ます。</p>
          )}
        </div>
      </section>
    </>
  );
}
