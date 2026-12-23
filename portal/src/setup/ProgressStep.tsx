// 進み具合と、終わった後の、このアプリの片付け。
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { post } from "../api";
import { Callout } from "../components/Callout";
import { Confirm } from "../components/Confirm";
import { defineText, useText } from "../i18n";
import { STATE_KEY } from "./SetupApp";
import type { RunView, SetupState, StepName, StepState } from "./types";

const TEXT = defineText(
  {
    names: {
      access: "作業の間の権限を付ける",
      seed: "常設部分を作る",
      key: "GitHub App の鍵を、キーコンテナーに入れる",
      commit: "設定を、リポジトリに書く",
      pipelines: "パイプラインで、ポータルを作る（40 分ほど）",
      portal: "ポータルが動いているか確かめる",
      restore: "作業の間の権限を外す",
      remove: "常設部分とポータルを消す（30 分ほど）",
    } as Record<StepName, string>,
    states: {
      waiting: "まだ",
      running: "実行中",
      done: "済み",
      failed: "止まりました",
    } as Record<StepState, string>,
    count: (count: number) => `${count} 件`,
    workflow: (done: boolean, ok: boolean) => (done ? (ok ? "成功" : "失敗") : "実行中"),
    keep: "この画面を閉じても、作業は続きます。同じ URL を開き、サインインし直すと、続きを見られます。",
    failed: "途中で止まりました",
    retry: "やり直す",
    retrying: "始めています",
    retryBody: "「やり直す」を押すと、止まったところから続けます。",
    change: "設定を選び直す",
    held: "作業の間だけ付けた、テナントの最上位の権限を、まだ外せていません。「やり直す」を押すと、最後に外します。",
    ask: "プル リクエストを作ってください",
    askBody:
      "main が保護されているので、このアプリからは直接書けません。下のボタンで GitHub を開き、プル リクエストを作ってください。検査が合格したらマージすると、続きが自動で進みます。",
    askButton: "プル リクエストを作る",
    error: "できませんでした。",
    done: "ポータルができました",
    doneBody:
      "ポータルを開き、サインインしてください。あなたが、最初の管理者です。「管理」の画面で、main の保護を設定し、基盤の構成を選んでデプロイします。",
    open: "ポータルを開く",
    remove: "初期設定アプリを消す",
    removeBody:
      "ポータルを開けることを確かめたら、消してください。このアプリの登録と、リソースグループ（rg-alz-setup）を消します。ポータルには、影響しません。",
    removeConfirm: "初期設定アプリを消しますか",
    removing: "消しています",
  },
  {
    names: {
      access: "Get the permissions for the work",
      seed: "Create the always-on part",
      key: "Store the GitHub App key in the key vault",
      commit: "Write the settings to the repository",
      pipelines: "Create the portal with the pipelines (about 40 minutes)",
      portal: "Check that the portal responds",
      restore: "Remove the permissions for the work",
      remove: "Delete the always-on part and the portal (about 30 minutes)",
    },
    states: { waiting: "Not yet", running: "Running", done: "Done", failed: "Stopped" },
    count: (count: number) => `${count} items`,
    workflow: (done: boolean, ok: boolean) => (done ? (ok ? "Succeeded" : "Failed") : "Running"),
    keep: "The work continues even if you close this page. Open the same URL and sign in again to see the progress.",
    failed: "The work stopped",
    retry: "Retry",
    retrying: "Starting",
    retryBody: "Retry continues from where it stopped.",
    change: "Change the settings",
    held: "The permissions at the top of the tenant, granted only for the work, are still there. Choose Retry, and they are removed at the end.",
    ask: "Create a pull request",
    askBody:
      "The main branch is protected, so this app cannot write to it directly. Open GitHub with the button below and create the pull request. Merge it once the check passes, and the rest continues by itself.",
    askButton: "Create the pull request",
    error: "Could not do this.",
    done: "Your portal is ready",
    doneBody:
      "Open the portal and sign in. You are its first administrator. On the Admin page, set up the protection of main, then choose the configuration of the platform and deploy it.",
    open: "Open the portal",
    remove: "Delete the setup app",
    removeBody:
      "Delete it once you have confirmed that the portal opens. This deletes the registration of this app and its resource group (rg-alz-setup). The portal is not affected.",
    removeConfirm: "Delete the setup app?",
    removing: "Deleting",
  },
);

/** `.progress__steps` の見た目の名前。 */
const LOOK: Record<StepState, string> = {
  waiting: "queued",
  running: "running",
  done: "succeeded",
  failed: "failed",
};

/** 最初からの設定の進み具合。終わったら、ポータルへ案内する。 */
export function ProgressStep({ run }: { run: RunView }) {
  const text = useText(TEXT);
  return (
    <>
      <Progress run={run} changeable />
      {run.state === "done" && (
        <>
          <Callout title={text.done}>
            <p>{text.doneBody}</p>
            <p>
              <a className="button" href={run.portal_url} target="_blank" rel="noreferrer">
                {text.open}
              </a>
            </p>
          </Callout>
          <RemoveApp>{text.removeBody}</RemoveApp>
        </>
      )}
    </>
  );
}

/** 段の一覧。止まったら、理由と、続けるボタンを出す。`changeable` なら、設定も選び直せる。 */
export function Progress({ run, changeable = false }: { run: RunView; changeable?: boolean }) {
  const text = useText(TEXT);
  const send = useSend();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const stopped = run.steps.find((step) => step.state === "failed");
  const asked = run.steps.find((step) => step.ask);

  const start = async (path: string) => {
    setBusy(true);
    setError("");
    try {
      await send(path, {});
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : text.error);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {run.state === "running" && <p>{text.keep}</p>}
      <ol className="progress__steps" aria-live="polite">
        {run.steps.map((step, index) => (
          <li key={step.name} data-state={LOOK[step.state]}>
            <span className="progress__number" aria-hidden="true">
              {index + 1}
            </span>
            <span className="progress__name">
              {text.names[step.name]}
              {step.latest && <span className="setup__latest">{step.latest}</span>}
              {step.name === "pipelines" &&
                run.workflows.map((workflow) => (
                  <span key={workflow.name} className="setup__latest">
                    <a href={workflow.url} target="_blank" rel="noreferrer">
                      {workflow.name}
                    </a>{" "}
                    {text.workflow(workflow.done, workflow.ok)}
                  </span>
                ))}
            </span>
            <span>
              {step.count > 0 && `${text.count(step.count)} `}
              {text.states[step.state]}
            </span>
          </li>
        ))}
      </ol>
      {asked && (
        <div role="alert">
          <Callout tone="warn" title={text.ask}>
            <p>{text.askBody}</p>
            <p>
              <a className="button" href={asked.ask} target="_blank" rel="noreferrer">
                {text.askButton}
              </a>
            </p>
          </Callout>
        </div>
      )}
      {stopped && (
        <div role="alert">
          <Callout tone="danger" title={text.failed}>
            <p>{stopped.error}</p>
            {run.held && <p>{text.held}</p>}
            <p>{text.retryBody}</p>
            <p className="steps__actions">
              <button
                type="button"
                className="button"
                disabled={busy}
                onClick={() => void start("/api/retry")}
              >
                {busy ? text.retrying : text.retry}
              </button>
              {changeable && (
                <button
                  type="button"
                  className="button button--ghost"
                  disabled={busy}
                  onClick={() => void start("/api/change")}
                >
                  {text.change}
                </button>
              )}
            </p>
            {error && <p className="form__error">{error}</p>}
          </Callout>
        </div>
      )}
    </>
  );
}

/** 役目を終えた、このアプリを消す。`children` は、消してよいかの説明。 */
export function RemoveApp({ children }: { children: string }) {
  const text = useText(TEXT);
  const send = useSend();
  const [asking, setAsking] = useState(false);
  return (
    <>
      <p>{children}</p>
      <p className="steps__actions">
        <button type="button" className="button" onClick={() => setAsking(true)}>
          {text.remove}
        </button>
      </p>
      {asking && (
        <Confirm
          title={text.removeConfirm}
          submit={text.remove}
          busyLabel={text.removing}
          danger
          onSubmit={() => send("/api/finish", {})}
          onClose={() => setAsking(false)}
        >
          <p>{children}</p>
        </Confirm>
      )}
    </>
  );
}

/** 作業を進める API を呼び、返ってきた状態を画面に出す。 */
export function useSend() {
  const queryClient = useQueryClient();
  return async (path: string, body: object) => {
    try {
      queryClient.setQueryData(STATE_KEY, await post<SetupState>(path, body));
    } catch (failure) {
      // サインインの期限切れなど、アプリの側の状態が変わっていることがある。
      void queryClient.invalidateQueries({ queryKey: STATE_KEY });
      throw failure;
    }
  };
}
