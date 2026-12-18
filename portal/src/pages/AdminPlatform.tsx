// 管理の画面の、基盤のデプロイと削除。ポータルは、GitHub のパイプラインを起動して、進み具合を見せるだけ。
// Azure を変えるのは、パイプライン（docs/design/DES-007-portal.md の 8 章）。

import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowUpRight,
  Ban,
  Check,
  CircleDashed,
  Hourglass,
  type LucideIcon,
  Minus,
  Rocket,
  Trash2,
  X,
} from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import {
  isActive,
  post,
  type Run,
  type RunState,
  type Session,
  type Step,
  usePipeline,
} from "../api";
import { Badge } from "../components/Badge";
import { Callout } from "../components/Callout";
import { ErrorState, Loading } from "../components/States";

const ACTIONS: Record<Run["action"], string> = {
  deploy: "デプロイ",
  destroy: "削除",
  plan: "差分の表示",
  change: "変更の反映",
  daily: "毎日の実行",
  manual: "手動の実行",
};

const STATES: Record<
  RunState,
  { label: string; tone: "neutral" | "ok" | "warn" | "danger" | "info"; icon: LucideIcon }
> = {
  queued: { label: "待ち", tone: "neutral", icon: Hourglass },
  running: { label: "実行中", tone: "info", icon: CircleDashed },
  succeeded: { label: "成功", tone: "ok", icon: Check },
  failed: { label: "失敗", tone: "danger", icon: X },
  cancelled: { label: "中止", tone: "warn", icon: Ban },
  skipped: { label: "実行なし", tone: "neutral", icon: Minus },
};

// スタックの名前（config/stacks.yaml）の、画面での呼び方。ここにない名前は、そのまま出す。
const STACKS: Record<string, string> = {
  bootstrap: "常設部分",
  "management-groups-canary": "検証用の階層（管理グループ）",
  "policy-canary": "検証用の階層（ポリシー）",
  "management-groups": "管理グループ",
  management: "ログ基盤と通知",
  connectivity: "ネットワーク",
  policy: "ポリシー",
  "landing-zones": "払い出し",
  verify: "残っているものがないことの確認",
};

const WHEN = new Intl.DateTimeFormat("ja-JP", { dateStyle: "medium", timeStyle: "short" });

function StateBadge({ state }: { state: RunState }) {
  const { label, tone, icon } = STATES[state];
  return (
    <Badge tone={tone} icon={icon}>
      {label}
    </Badge>
  );
}

/** だれが起動したか。ポータルから起動したものだけ、名前が分かる。 */
function startedBy(run: Run) {
  if (run.by) return run.by;
  if (run.action === "change") return "main へのマージ";
  if (run.action === "daily") return "定期実行";
  return "GitHub から";
}

export function PlatformSection({ platform }: { platform: Session["platform"] }) {
  const ready = platform.github_app === "installed";
  return (
    <section className="entry" aria-labelledby="platform-title">
      <h2 className="entry__title" id="platform-title">
        基盤
      </h2>
      <p className="entry__note">
        デプロイと削除。Azure を変えるのは GitHub のパイプラインで、ポータルは起動するだけです
      </p>
      <div className="entry__body">
        {ready ? (
          <Operations platform={platform} />
        ) : (
          <p>初期設定（GitHub との連携）が済むと、ここから基盤をデプロイできます。</p>
        )}
      </div>
    </section>
  );
}

function Operations({ platform }: { platform: Session["platform"] }) {
  const pipeline = usePipeline();
  const client = useQueryClient();
  const [asking, setAsking] = useState<"deploy" | "destroy" | null>(null);

  // 動いていたものが終わったら、基盤の状態（枠が持っている）と、サブスクリプションを読み直す。
  const active = isActive(pipeline.data?.shown?.state);
  const wasActive = useRef(false);
  useEffect(() => {
    if (wasActive.current && !active) {
      client.invalidateQueries({ queryKey: ["session"] });
      client.invalidateQueries({ queryKey: ["subscriptions"] });
    }
    wasActive.current = active;
  }, [active, client]);

  if (pipeline.isPending) return <Loading label="基盤のパイプラインを確かめています" rows={2} />;
  if (pipeline.isError) {
    return <ErrorState error={pipeline.error} onRetry={() => pipeline.refetch()} />;
  }

  const { shown, runs } = pipeline.data;
  const started = () => {
    setAsking(null);
    client.invalidateQueries({ queryKey: ["pipeline"] });
    client.invalidateQueries({ queryKey: ["session"] });
  };

  return (
    <>
      <dl className="kv">
        <dt>状態</dt>
        <dd>
          <PlatformState platform={platform} running={active ? shown : null} />
        </dd>
        <dt>構成</dt>
        <dd className="mono">{platform.profile}</dd>
      </dl>
      <p className="steps__actions">
        <button
          type="button"
          className="button"
          disabled={active}
          onClick={() => setAsking("deploy")}
        >
          <Rocket size={15} aria-hidden="true" />
          基盤をデプロイする
        </button>
        <button
          type="button"
          className="button button--danger"
          disabled={active}
          onClick={() => setAsking("destroy")}
        >
          <Trash2 size={15} aria-hidden="true" />
          基盤を削除する
        </button>
      </p>
      {active && <p>動いている間は、次のデプロイや削除を始められません。</p>}

      {asking === "deploy" && (
        <DeployDialog
          deployed={platform.deployed}
          onClose={() => setAsking(null)}
          onStarted={started}
        />
      )}
      {asking === "destroy" && (
        <DestroyDialog
          rootId={platform.root_id}
          onClose={() => setAsking(null)}
          onStarted={started}
        />
      )}

      {shown && <Progress run={shown} steps={shown.steps} />}
      <History runs={runs} />
    </>
  );
}

function PlatformState({
  platform,
  running,
}: {
  platform: Session["platform"];
  running: Run | null;
}) {
  if (running) {
    return (
      <Badge tone="info" icon={CircleDashed}>
        {running.action === "destroy" ? "削除中" : "デプロイ中"}
      </Badge>
    );
  }
  return platform.deployed ? (
    <Badge tone="ok" icon={Check}>
      デプロイ済み
    </Badge>
  ) : (
    <Badge tone="warn" icon={CircleDashed}>
      未デプロイ
    </Badge>
  );
}

// --- 進み具合 --------------------------------------------------------------

const PHASES = { plan: "差分の確認", apply: "適用", spec: "実環境テスト" };

function Progress({ run, steps }: { run: Run; steps: Step[] }) {
  const done = steps.filter((step) => step.state === "succeeded").length;
  const active = isActive(run.state);
  return (
    <section className="progress" aria-labelledby="progress-title">
      <h3 className="progress__title" id="progress-title">
        {active ? "いまの" : "最後の"}
        {ACTIONS[run.action]}
        <StateBadge state={run.state} />
      </h3>
      <p className="progress__meta">
        {startedBy(run)} ・ <time dateTime={run.started}>{WHEN.format(new Date(run.started))}</time>
        {run.url && (
          <>
            {" ・ "}
            <a href={run.url} target="_blank" rel="noreferrer">
              GitHub で見る
              <ArrowUpRight size={13} aria-hidden="true" />
            </a>
          </>
        )}
      </p>
      <div
        className="meter"
        role="progressbar"
        aria-label="終わったスタック"
        aria-valuemin={0}
        aria-valuemax={steps.length}
        aria-valuenow={done}
        aria-valuetext={`${steps.length} 個のうち ${done} 個が終わった`}
      >
        <span style={{ width: `${steps.length ? (done / steps.length) * 100 : 0}%` }} />
      </div>
      <ol className="progress__steps">
        {steps.map((step, index) => (
          <li key={step.name} data-state={step.state}>
            <span className="progress__number" aria-hidden="true">
              {index + 1}
            </span>
            <span className="progress__name">
              {STACKS[step.name] ?? step.name}
              {step.name in STACKS && step.name !== "verify" && (
                <span className="progress__id mono">{step.name}</span>
              )}
            </span>
            <span className="progress__state">
              <StateBadge state={step.state} />
              {step.phase && (
                <span className="progress__phase">
                  {run.action === "destroy" && step.phase === "apply" ? "削除" : PHASES[step.phase]}
                </span>
              )}
              {step.url && (
                <a href={step.url} target="_blank" rel="noreferrer">
                  ログ
                  <ArrowUpRight size={13} aria-hidden="true" />
                </a>
              )}
            </span>
          </li>
        ))}
      </ol>
      {run.state === "failed" && (
        <Callout tone="danger" title={`${ACTIONS[run.action]}が、途中で失敗しました`}>
          <p>
            失敗したところの「ログ」で原因を確かめ、直してから、もう一度実行してください。できているものは、そのまま残り、続きから進みます。手順は{" "}
            <Link to="/docs/OPS-002">基盤のデプロイと削除の手順</Link> にあります。
          </p>
        </Callout>
      )}
    </section>
  );
}

function History({ runs }: { runs: Run[] }) {
  if (runs.length === 0) return null;
  return (
    <section aria-labelledby="history-title">
      <h3 className="progress__title" id="history-title">
        履歴
      </h3>
      <p className="progress__meta">基盤のパイプラインの、最近の 10 回</p>
      <table className="plain stack">
        <thead>
          <tr>
            <th scope="col">いつ</th>
            <th scope="col">何を</th>
            <th scope="col">だれが</th>
            <th scope="col">結果</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <tr key={run.id || run.started}>
              <th scope="row">
                <time dateTime={run.started}>{WHEN.format(new Date(run.started))}</time>
              </th>
              <td data-label="何を">
                {run.url ? (
                  <a href={run.url} target="_blank" rel="noreferrer">
                    {ACTIONS[run.action]}
                  </a>
                ) : (
                  ACTIONS[run.action]
                )}
              </td>
              <td data-label="だれが">{startedBy(run)}</td>
              <td data-label="結果">
                <StateBadge state={run.state} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

// --- 確かめてから、起動する ------------------------------------------------

function Confirm({
  title,
  children,
  submit,
  danger = false,
  ready = true,
  path,
  body,
  onClose,
  onStarted,
}: {
  title: string;
  children: ReactNode;
  submit: string;
  danger?: boolean;
  ready?: boolean;
  path: string;
  body: Record<string, string>;
  onClose: () => void;
  onStarted: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => dialog.current?.showModal(), []);

  const start = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await post<Run>(path, body);
      onStarted();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "始められませんでした。");
      setBusy(false);
    }
  };

  return (
    <dialog ref={dialog} className="dialog" aria-labelledby="confirm-title" onClose={onClose}>
      <form onSubmit={start}>
        <h3 className="dialog__title" id="confirm-title">
          {title}
        </h3>
        <div className="dialog__body">{children}</div>
        {error && (
          <p role="alert" className="dialog__error">
            {error}
          </p>
        )}
        <p className="dialog__actions">
          <button
            type="submit"
            className={danger ? "button button--danger" : "button"}
            disabled={busy || !ready}
          >
            {busy ? "始めています" : submit}
          </button>
          <button type="button" className="button button--ghost" onClick={onClose}>
            やめる
          </button>
        </p>
      </form>
    </dialog>
  );
}

type DialogProps = { onClose: () => void; onStarted: () => void };

function DeployDialog({ deployed, ...rest }: DialogProps & { deployed: boolean }) {
  return (
    <Confirm
      title="基盤をデプロイしますか"
      submit="デプロイを始める"
      path="/api/platform/deploy"
      body={{}}
      {...rest}
    >
      <p>
        管理グループの階層、ログ基盤、共有ネットワーク、ポリシー、払い出しを、上から順に適用します。30
        分ほどかかります。
      </p>
      {deployed && (
        <p>基盤は、すでにデプロイ済みです。もう一度デプロイすると、設定どおりの状態に戻します。</p>
      )}
      <p>
        先に、検証用の階層へ適用して、実環境テストに合格してから、本番へ進みます。どこかで失敗すると、その先は変わりません。
      </p>
    </Confirm>
  );
}

function DestroyDialog({ rootId, ...rest }: DialogProps & { rootId: string }) {
  const [typed, setTyped] = useState("");
  return (
    <Confirm
      title="基盤を削除しますか"
      submit="削除を始める"
      danger
      ready={typed === rootId}
      path="/api/platform/destroy"
      body={{ confirm: typed }}
      {...rest}
    >
      <p>
        基盤が作ったものを、下から順に削除します。管理グループの階層、ポリシー、共有ネットワーク、ログ基盤、払い出しで作った
        VNet や予算が消えます。
      </p>
      <p>
        サブスクリプションそのものと、利用者が作ったリソース、常設部分（このポータル、state、CI 用の
        ID）は残ります。利用者のリソースが払い出しの VNet
        に残っていると、削除は、払い出しのところで止まります。
      </p>
      <p>
        消えるものと残るものの一覧は、<Link to="/docs/OPS-002">基盤のデプロイと削除の手順</Link>{" "}
        にあります。
      </p>
      <label className="dialog__field">
        確かめのため、最上位の管理グループ ID（<span className="mono">{rootId}</span>
        ）を入力してください
        <span className="field">
          <input
            type="text"
            value={typed}
            autoComplete="off"
            autoCapitalize="off"
            spellCheck={false}
            onChange={(event) => setTyped(event.target.value.trim())}
          />
        </span>
      </label>
    </Confirm>
  );
}
