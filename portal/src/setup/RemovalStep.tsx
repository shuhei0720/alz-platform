// やめるときの、全部の片付け。すでに常設部分があるテナントでサインインすると、選べる。
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { get } from "../api";
import { Callout } from "../components/Callout";
import { Confirm } from "../components/Confirm";
import { ErrorState } from "../components/States";
import { defineText, useText } from "../i18n";
import { Progress, RemoveApp, useSend } from "./ProgressStep";
import type { Installed, SetupState } from "./types";

const TEXT = defineText(
  {
    found: (id: string) => `このテナントには、すでにポータルがあります（${id}）`,
    where: (name: string) => `置き場所のサブスクリプション: ${name}`,
    again: "設定をやり直すときは、このまま下へ進んでください。",
    stop: "使うのをやめるときは、ポータルで基盤を削除してから（「ふだんは残すものも消す」を選ぶ）、ここで残りを全部消せます。",
    open: "全部消す",
    title: "ポータルと常設部分を、全部消しますか",
    body: "元に戻せません。消えるもの:",
    gone: [
      "ポータルと、申請と承認の記録",
      "基盤の状態の記録（Terraform の state）と、パイプラインが使う ID",
      "ポータルのサインイン用のアプリ登録、エージェントの ID、独自のロール",
      "最上位の管理グループ。中のサブスクリプションは、テナントの直下へ移します",
    ],
    keeps:
      "残るもの: サブスクリプションと、その中の利用者のリソース。GitHub のリポジトリと GitHub App。",
    remaining: (names: string) => `基盤のものが残っています: ${names}`,
    remainingBody:
      "チームのグループと、アプリの登録も、残っているはずです。ここからは消えません。先にポータルで「ふだんは残すものも消す」を選んで削除しないと、後は、Azure の画面で 1 つずつ消すことになります。",
    confirm: (id: string) => `確かめるために、${id} と書いてください`,
    start: "全部消し始める",
    starting: "始めています",
    running: (id: string) => `${id} の片付け`,
    done: "全部消えました",
    github:
      "GitHub には、リポジトリと GitHub App が残っています。使わないなら、GitHub の画面で消してください。リポジトリを残すときは、Actions を止めてください（毎日の実行が、失敗し続けます）。",
    app: "最後に、この初期設定アプリの登録と、リソースグループ（rg-alz-setup）を消します。",
  },
  {
    found: (id: string) => `This tenant already has a portal (${id})`,
    where: (name: string) => `Subscription it is in: ${name}`,
    again: "To redo the settings, just continue below.",
    stop: "To stop using it, first destroy the platform in the portal (select “Also delete what normally stays”). Then you can delete everything that is left here.",
    open: "Delete everything",
    title: "Delete the portal and the always-on part?",
    body: "This cannot be undone. What is deleted:",
    gone: [
      "The portal, and the records of requests and approvals",
      "The record of the platform (Terraform state) and the identities of the pipelines",
      "The app registration for signing in to the portal, the identities of the agents, and the custom roles",
      "The top-level management groups. Their subscriptions move directly under the tenant",
    ],
    keeps:
      "What stays: the subscriptions and the resources of users in them, and the GitHub repository and GitHub App.",
    remaining: (names: string) => `Parts of the platform are still there: ${names}`,
    remainingBody:
      "The team groups and app registrations are probably still there too. They are not deleted here. Destroy the platform in the portal with “Also delete what normally stays” first. Otherwise you have to delete them one by one in the Azure portal later.",
    confirm: (id: string) => `Type ${id} to confirm`,
    start: "Start deleting everything",
    starting: "Starting",
    running: (id: string) => `Deleting ${id}`,
    done: "Everything is deleted",
    github:
      "The repository and the GitHub App are still on GitHub. If you do not need them, delete them on GitHub. If you keep the repository, turn off Actions (the daily run would keep failing).",
    app: "Finally, this deletes the registration of this setup app and its resource group (rg-alz-setup).",
  },
);

/** すでにある常設部分。なければ、何も出さない。 */
export function InstalledNotice() {
  const text = useText(TEXT);
  const installed = useQuery({
    queryKey: ["installed"],
    queryFn: () => get<Installed[]>("/api/installed"),
  });
  const [asking, setAsking] = useState<Installed | null>(null);
  if (installed.error) {
    return <ErrorState error={installed.error} onRetry={() => void installed.refetch()} />;
  }
  return (
    <>
      {installed.data?.map((item) => (
        <Callout key={item.id} title={text.found(item.root_id)}>
          {item.subscription && <p>{text.where(item.subscription)}</p>}
          <p>{text.again}</p>
          <p>{text.stop}</p>
          <p>
            <button type="button" className="button button--danger" onClick={() => setAsking(item)}>
              {text.open}
            </button>
          </p>
        </Callout>
      ))}
      {asking && <ConfirmRemoval item={asking} onClose={() => setAsking(null)} />}
    </>
  );
}

function ConfirmRemoval({ item, onClose }: { item: Installed; onClose: () => void }) {
  const text = useText(TEXT);
  const send = useSend();
  const [typed, setTyped] = useState("");
  return (
    <Confirm
      title={text.title}
      submit={text.start}
      busyLabel={text.starting}
      danger
      ready={typed === item.root_id}
      onSubmit={() => send("/api/removal", { id: item.id, confirm: typed })}
      onClose={onClose}
    >
      <p>{text.body}</p>
      <ul>
        {text.gone.map((name) => (
          <li key={name}>{name}</li>
        ))}
      </ul>
      <p>{text.keeps}</p>
      {item.remaining.length > 0 && (
        <Callout tone="warn" title={text.remaining(item.remaining.join(", "))}>
          <p>{text.remainingBody}</p>
        </Callout>
      )}
      <label className="dialog__field">
        {text.confirm(item.root_id)}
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

/** 片付けの進み具合。終わったら、このアプリも消す。 */
export function RemovalStep({ removal }: { removal: NonNullable<SetupState["removal"]> }) {
  const text = useText(TEXT);
  return (
    <section>
      <h2>{text.running(removal.root_id)}</h2>
      <Progress run={removal.run} />
      {removal.run.state === "done" && (
        <>
          <Callout title={text.done}>
            <p>{text.github}</p>
          </Callout>
          <RemoveApp>{text.app}</RemoveApp>
        </>
      )}
    </section>
  );
}
