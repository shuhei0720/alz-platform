// 管理の画面の、定期通知（FR-PRT-17）。設定を確かめ、いますぐ実行し、試しのメールを送る。
// 設定を変えるのは、「基盤の設定」の申請（ほかの設定と同じ）。

import { useQueryClient } from "@tanstack/react-query";
import { Ban, Check, CircleDashed, type LucideIcon, Mail, Play, X } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router";
import { ApiError, type NotifyRun, post, useNotifications } from "../api";
import { Badge } from "../components/Badge";
import { Confirm } from "../components/Confirm";
import { ErrorState, Loading } from "../components/States";

const WHEN = new Intl.DateTimeFormat("ja-JP", { dateStyle: "medium", timeStyle: "short" });

const FREQUENCIES = {
  weekly: "毎週月曜の朝 8 時すぎ",
  daily: "毎日の朝 8 時すぎ",
};

const STATES: Record<
  NotifyRun["state"],
  { label: string; tone: "ok" | "info" | "danger" | "warn"; icon: LucideIcon }
> = {
  running: { label: "実行中", tone: "info", icon: CircleDashed },
  done: { label: "完了", tone: "ok", icon: Check },
  failed: { label: "失敗", tone: "danger", icon: X },
  stopped: { label: "途中で止まった", tone: "warn", icon: Ban },
};

export function NotificationsSection({ deployed }: { deployed: boolean }) {
  return (
    <section className="entry" aria-labelledby="notifications-title">
      <h2 className="entry__title" id="notifications-title">
        定期通知
      </h2>
      <p className="entry__note">
        リスクの高い項目を、サブスクリプションごとにまとめて、ホームの「お知らせ」に出します
      </p>
      <div className="entry__body">
        <Notifications deployed={deployed} />
      </div>
    </section>
  );
}

function Notifications({ deployed }: { deployed: boolean }) {
  // 画面から始めた時刻。ジョブが動き出すまで 1 分ほどかかるので、時計のずれも見込んで、少し前にする。
  const [since, setSince] = useState<string | null>(null);
  const settings = useNotifications(since);
  const client = useQueryClient();
  const [asking, setAsking] = useState(false);

  if (settings.isPending) return <Loading label="定期通知の設定を読み込んでいます" rows={2} />;
  if (settings.isError) {
    return <ErrorState error={settings.error} onRetry={() => settings.refetch()} />;
  }
  const { frequency, policies, email, sender, runs } = settings.data;
  const running = runs.some((run) => run.state === "running");

  const run = async () => {
    await post("/api/platform/notifications/run", {});
    setAsking(false);
    setSince(new Date(Date.now() - 60_000).toISOString().slice(0, 19));
    client.invalidateQueries({ queryKey: ["notifications"] });
    client.invalidateQueries({ queryKey: ["notices"] });
  };

  return (
    <>
      <dl className="kv">
        <dt>頻度</dt>
        <dd>{FREQUENCIES[frequency]}（日本時間）</dd>
        <dt>知らせるもの</dt>
        <dd>
          Defender for Cloud の重大度「高」の推奨事項
          {policies.length > 0 && (
            <>
              と、重要と定めたポリシーの非準拠（
              {policies.map((policy, index) => (
                <span key={policy}>
                  {index > 0 && "、"}
                  <span className="mono">{policy}</span>
                </span>
              ))}
              ）
            </>
          )}
        </dd>
        <dt>宛先</dt>
        <dd>
          払い出したサブスクリプションは所有者、基盤用のサブスクリプションはセキュリティの連絡先
        </dd>
        <dt>メール</dt>
        <dd>
          {!email
            ? "送らない（お知らせだけ）"
            : sender
              ? `送る（差出人 ${sender}）`
              : "送る設定です。送信の窓口は、次のポータルのデプロイで作られます"}
        </dd>
      </dl>
      <p className="steps__actions">
        <button
          type="button"
          className="button"
          disabled={!deployed || running}
          onClick={() => setAsking(true)}
        >
          <Play size={15} aria-hidden="true" />
          いますぐ実行する
        </button>
        <Link className="button button--ghost" to="/requests/new/settings">
          設定を変える
        </Link>
      </p>
      {!deployed && <p>基盤がデプロイされると、実行できます。</p>}
      {since && (running || !runs.some((run) => run.at >= since)) && (
        <p role="status">
          始めました。動き出すまで 1
          分ほど、終わるまで数分かかります。結果は、下の「実行の記録」に出ます。
        </p>
      )}
      {asking && (
        <Confirm
          title="定期通知を、いますぐ実行しますか"
          submit="実行する"
          busyLabel="始めています"
          onSubmit={run}
          onClose={() => setAsking(false)}
        >
          <p>
            リスクの高い項目を集め直して、お知らせを書き直します。いつもの時刻の実行は、そのまま残ります。
          </p>
          {email && sender && <p>項目のある宛先には、メールも届きます。</p>}
        </Confirm>
      )}
      {email && sender && <TestMail />}
      <Runs runs={runs} />
    </>
  );
}

/** 試しのメール。届くかどうかを、基盤管理者が自分で確かめる。 */
function TestMail() {
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);

  const send = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setResult(null);
    try {
      await post("/api/platform/notifications/test-mail", { to });
      setResult({
        ok: true,
        text: "送りました。届くまで数分かかることがあります。迷惑メールのフォルダーも確かめてください。",
      });
    } catch (failure) {
      setResult({
        ok: false,
        text: failure instanceof ApiError ? failure.message : "送れませんでした。",
      });
    }
    setBusy(false);
  };

  return (
    <form className="test-mail" onSubmit={send} aria-labelledby="test-mail-title">
      <h3 className="progress__title" id="test-mail-title">
        試しのメール
      </h3>
      <p className="progress__meta">
        メールが届くかを確かめます。送れるのは、定期通知と合わせて 1 時間に 10 通までです
      </p>
      <label className="test-mail__field">
        宛先
        <span className="field">
          <input
            type="email"
            inputMode="email"
            autoComplete="email"
            required
            value={to}
            onChange={(event) => setTo(event.target.value.trim())}
          />
        </span>
      </label>
      <button type="submit" className="button button--ghost" disabled={busy || to === ""}>
        <Mail size={15} aria-hidden="true" />
        {busy ? "送っています" : "送る"}
      </button>
      {result && (
        <p role={result.ok ? "status" : "alert"} className={result.ok ? "" : "dialog__error"}>
          {result.text}
        </p>
      )}
    </form>
  );
}

function Runs({ runs }: { runs: NotifyRun[] }) {
  if (runs.length === 0) return <p>まだ実行していません。</p>;
  return (
    <section aria-labelledby="notify-runs-title">
      <h3 className="progress__title" id="notify-runs-title">
        実行の記録
      </h3>
      <p className="progress__meta">最近の 10 回</p>
      <table className="plain stack">
        <thead>
          <tr>
            <th scope="col">いつ</th>
            <th scope="col">きっかけ</th>
            <th scope="col">結果</th>
            <th scope="col">知らせた内容</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => {
            const { label, tone, icon } = STATES[run.state];
            return (
              <tr key={run.at + run.trigger}>
                <th scope="row">
                  <time dateTime={run.at}>{WHEN.format(new Date(run.at))}</time>
                </th>
                <td data-label="きっかけ">
                  {run.trigger === "manual" ? `手動（${run.who}）` : "定期"}
                </td>
                <td data-label="結果">
                  <Badge tone={tone} icon={icon}>
                    {label}
                  </Badge>
                </td>
                <td data-label="知らせた内容">{summary(run)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}

function summary(run: NotifyRun) {
  if (run.state !== "done" || run.subscriptions === null) return "";
  if (run.subscriptions === 0) return "基盤がないので、確かめていません";
  const parts = [`${run.subscriptions} 個のうち ${run.notified} 個に、合わせて ${run.items} 件`];
  if (run.mail) parts.push(`メール ${run.sent} 通`);
  if (run.failed) parts.push(`送れなかった宛先: ${run.failed}`);
  return parts.join("。");
}
