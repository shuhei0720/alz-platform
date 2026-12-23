// 初期設定。上から順に進める 1 枚の画面。どこまで進んだかは、アプリ（サーバー）が覚えている。
import { useQuery } from "@tanstack/react-query";
import { Compass } from "lucide-react";
import type { ReactNode } from "react";
import { get } from "../api";
import { Callout } from "../components/Callout";
import { LanguageSwitch } from "../components/Shell";
import { ErrorState, Loading } from "../components/States";
import { defineText, useText } from "../i18n";
import { ProgressStep } from "./ProgressStep";
import { InstalledNotice, RemovalStep } from "./RemovalStep";
import { RepositoryStep } from "./RepositoryStep";
import { SettingsStep } from "./SettingsStep";
import type { SetupState } from "./types";

const TEXT = defineText(
  {
    title: "Azure Landing Zones の初期設定",
    sub: "まだ何もないテナントに、ポータルを作る",
    language: "表示する言語",
    lead: "上から順に進めると、最後に、あなた専用のポータルができます。その後の操作（基盤のデプロイ、申請、削除）は、全部ポータルで行います。",
    time: "画面の操作は 10 分ほど、その後の自動の作業は 1 時間ほどです。",
    demo: "見本です。Azure にも GitHub にも、何も作りません。",
    steps: ["サインインする", "リポジトリをつなぐ", "設定を決める", "実行する"],
    signIn: "Azure にサインインする",
    signInBody:
      "Azure の画面で「作成」を押した本人だけが、使えます。グローバル管理者のアカウントが要ります。はじめてサインインするときに、このアプリが使う権限への同意を求められます。",
    signedIn: (name: string, account: string) => `${name}（${account}）でサインインしています。`,
    problems: {
      signin: "サインインをやめたか、断られました。もう一度サインインしてください。",
      "signin-person":
        "このアカウントでは使えません。Azure の画面で「作成」を押したアカウントで、サインインしてください。",
      "signin-state":
        "サインインを始めてから、時間がたちすぎました。もう一度サインインしてください。",
      "github-state": "GitHub の画面を、このアプリから開いてください。",
      "github-code": "GitHub App を作れませんでした。もう一度作ってください。",
    } as Record<string, string>,
    problem: "うまくいきませんでした",
    unknown: "少し待って、もう一度試してください。",
    expired: "サインインの期限が切れました",
    expiredBody: "もう一度サインインしてください。進んだところは、そのまま残っています。",
    finished: "初期設定は終わりました",
    finishedBody:
      "このアプリは、Azure から消えていきます（数分）。この画面は閉じてください。これからは、ポータルを使います。",
    open: "ポータルを開く",
    removed: "片付けは終わりました",
    removedBody: "このアプリは、Azure から消えていきます（数分）。この画面は閉じてください。",
  },
  {
    title: "Azure Landing Zones setup",
    sub: "Create the portal in a tenant that has nothing yet",
    language: "Language",
    lead: "Work from top to bottom, and you end up with your own portal. Everything after that (deploying the platform, requests, removal) happens in the portal.",
    time: "The screens take about 10 minutes. The automated work after that takes about an hour.",
    demo: "This is a demo. Nothing is created in Azure or GitHub.",
    steps: ["Sign in", "Connect a repository", "Choose the settings", "Run"],
    signIn: "Sign in to Azure",
    signInBody:
      "Only the person who chose Create in the Azure portal can use this app. You need a Global Administrator account. The first time you sign in, you are asked to consent to the permissions this app uses.",
    signedIn: (name: string, account: string) => `Signed in as ${name} (${account}).`,
    problems: {
      signin: "The sign-in was cancelled or refused. Sign in again.",
      "signin-person":
        "This account cannot use the app. Sign in with the account that chose Create in the Azure portal.",
      "signin-state": "Too much time passed since the sign-in started. Sign in again.",
      "github-state": "Open the GitHub page from this app.",
      "github-code": "Could not create the GitHub App. Create it again.",
    },
    problem: "That did not work",
    unknown: "Wait a moment and try again.",
    expired: "The sign-in expired",
    expiredBody: "Sign in again. What is already done stays as it is.",
    finished: "The setup is finished",
    finishedBody:
      "This app is being removed from Azure (it takes a few minutes). Close this page. From now on, use the portal.",
    open: "Open the portal",
    removed: "Everything is deleted",
    removedBody: "This app is being removed from Azure (it takes a few minutes). Close this page.",
  },
);

export const STATE_KEY = ["state"];

export function SetupApp() {
  const text = useText(TEXT);
  const state = useQuery({
    queryKey: STATE_KEY,
    queryFn: () => get<SetupState>("/api/state"),
    // 動いている間は、進み具合を読み続ける。
    refetchInterval: (query) => {
      const { run, removal } = query.state.data ?? {};
      return (run ?? removal?.run)?.state === "running" ? 5000 : false;
    },
  });

  return (
    <div className="site">
      <header className="banner">
        <h1 className="banner__title">
          <span className="banner__mark">
            <Compass size={20} aria-hidden="true" />
          </span>
          {text.title}
        </h1>
        <p className="banner__sub">{text.sub}</p>
      </header>
      <main className="setup">
        <p className="setup__language">
          <LanguageSwitch label={text.language} />
        </p>
        {state.data ? (
          <Steps state={state.data} />
        ) : state.error ? (
          <ErrorState error={state.error} onRetry={() => void state.refetch()} />
        ) : (
          <Loading />
        )}
      </main>
    </div>
  );
}

function Steps({ state }: { state: SetupState }) {
  const text = useText(TEXT);
  const problem = new URLSearchParams(window.location.search).get("problem");
  const { person, run, removal } = state;
  // いまする段。前の段が終わるまで、後の段は開かない。
  const current = !person ? 0 : !state.repository ? 1 : !run ? 2 : 3;
  if (state.finished) {
    return (
      <Callout title={removal ? text.removed : text.finished}>
        <p>{removal ? text.removedBody : text.finishedBody}</p>
        {run && (
          <p>
            <a className="button" href={run.portal_url}>
              {text.open}
            </a>
          </p>
        )}
      </Callout>
    );
  }
  // 作業の途中で、サインインの期限が切れた。
  const expired = !person && (run || removal) && (
    <div role="alert">
      <Callout tone="danger" title={text.expired}>
        <p>{text.expiredBody}</p>
        <p>
          <a className="button" href="/signin">
            {text.signIn}
          </a>
        </p>
      </Callout>
    </div>
  );
  if (removal) {
    return (
      <>
        {state.demo && <Callout tone="warn" title={text.demo} />}
        {expired}
        <RemovalStep removal={removal} />
      </>
    );
  }
  return (
    <>
      {state.demo && <Callout tone="warn" title={text.demo} />}
      <p>{text.lead}</p>
      <p>{text.time}</p>
      {expired}
      {problem && !run && (
        <div role="alert">
          <Callout tone="danger" title={text.problem}>
            <p>{text.problems[problem] ?? text.unknown}</p>
          </Callout>
        </div>
      )}
      <ol className="steps">
        <Step number={1} title={text.steps[0]} current={current}>
          {person ? (
            <>
              <p>{text.signedIn(person.name, person.account)}</p>
              {!run && <InstalledNotice />}
            </>
          ) : expired ? null : (
            <>
              <p>{text.signInBody}</p>
              <p className="steps__actions">
                <a className="button" href="/signin">
                  {text.signIn}
                </a>
              </p>
            </>
          )}
        </Step>
        <Step number={2} title={text.steps[1]} current={current}>
          {current >= 1 && <RepositoryStep state={state} />}
        </Step>
        <Step number={3} title={text.steps[2]} current={current}>
          {current === 2 && <SettingsStep state={state} />}
        </Step>
        <Step number={4} title={text.steps[3]} current={current}>
          {run && <ProgressStep run={run} />}
        </Step>
      </ol>
    </>
  );
}

function Step({
  number,
  title,
  current,
  children,
}: {
  number: number;
  title: string | undefined;
  current: number;
  children: ReactNode;
}) {
  const position = number - 1;
  const state = position < current ? "done" : position === current ? "current" : "waiting";
  return (
    <li
      className="steps__item"
      data-state={state}
      aria-current={state === "current" ? "step" : undefined}
    >
      <span className="steps__number" aria-hidden="true">
        {number}
      </span>
      <h2 className="steps__title">{title}</h2>
      {children && <div className="steps__body">{children}</div>}
    </li>
  );
}
