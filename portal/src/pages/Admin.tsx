// 基盤管理者の画面。いまは、初期設定（GitHub App を作って、リポジトリにインストールする）だけがある。

import { useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, Check, RotateCw } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { post, type Registration, type Session, type Setup, useSetup } from "../api";
import { Badge } from "../components/Badge";
import { Callout } from "../components/Callout";
import { Empty, ErrorState, Loading } from "../components/States";

export function Admin({ session }: { session: Session }) {
  if (!session.user.admin) {
    return (
      <Empty title="基盤管理者だけが使えます">
        <p>この画面は、基盤管理者のためのものです。</p>
        <p>
          <Link className="button" to="/">
            ホームへ戻る
          </Link>
        </p>
      </Empty>
    );
  }
  return (
    <>
      <header className="entry">
        <h1 className="entry__title">管理</h1>
        <div className="entry__body">
          <p>
            基盤管理者のための画面です。ポータルを使いはじめるための初期設定を、ここで行います。
          </p>
        </div>
      </header>
      <Returned repository={session.platform.repository} />
      <section className="entry" aria-labelledby="setup-title">
        <h2 className="entry__title" id="setup-title">
          初期設定
        </h2>
        <p className="entry__note">GitHub との連携。はじめに 1 回だけ行います</p>
        <div className="entry__body">
          <SetupSteps platform={session.platform} />
        </div>
      </section>
    </>
  );
}

/** GitHub から戻ってきたときの知らせ。結果は、URL の `setup` に入っている。 */
function Returned({ repository }: { repository: string }) {
  const [params] = useSearchParams();
  const owner = repository.split("/")[0];
  switch (params.get("setup")) {
    case null:
      return null;
    case "created":
      return (
        <Callout title="GitHub App を作りました">
          <p>続けて、下の 2 つ目の手順で、リポジトリにインストールしてください。</p>
        </Callout>
      );
    case "state":
      return (
        <Callout tone="danger" title="GitHub App を作れませんでした">
          <p>
            この画面から始めた操作ではないか、始めてから 1 時間を過ぎています。GitHub に App
            ができていたら削除して、はじめからやり直してください。
          </p>
        </Callout>
      );
    case "owner":
      return (
        <Callout tone="danger" title="GitHub App の持ち主が、リポジトリの持ち主と違います">
          <p>
            App は、リポジトリの持ち主（{owner}）のものとして作ります。GitHub で、いま作った App
            を削除してから、{owner} としてサインインして、やり直してください。
          </p>
        </Callout>
      );
    case "vault":
      return (
        <Callout tone="danger" title="GitHub App の鍵を、キーコンテナーに取り込めませんでした">
          <p>
            鍵は、どこにも残っていません。GitHub で、いま作った App
            を削除してから、やり直してください。繰り返すときは、
            <Link to="/docs/OPS-001">初期構築の手順</Link>
            の「うまくいかないとき」を見てください。
          </p>
        </Callout>
      );
    default:
      return (
        <Callout tone="danger" title="GitHub App を作れませんでした">
          <p>
            GitHub が、作成を受け付けませんでした。GitHub に App
            ができていたら削除して、はじめからやり直してください。
          </p>
        </Callout>
      );
  }
}

function SetupSteps({ platform }: { platform: Session["platform"] }) {
  const { repository } = platform;
  const setup = useSetup();
  const [params] = useSearchParams();
  const client = useQueryClient();

  // ここで確かめ直した結果が、枠（ホームやメニュー）の持っている状態と違えば、枠も読み直す。
  const found = setup.data?.state;
  const known = platform.github_app;
  useEffect(() => {
    if (found && found !== known) client.invalidateQueries({ queryKey: ["session"] });
  }, [found, known, client]);

  if (setup.isPending) return <Loading label="初期設定の状態を確かめています" rows={2} />;
  if (setup.isError) return <ErrorState error={setup.error} onRetry={() => setup.refetch()} />;

  const { state, slug, app_url, install_url } = setup.data;
  const again = (
    <button type="button" className="button button--ghost" onClick={() => setup.refetch()}>
      <RotateCw size={15} aria-hidden="true" />
      {setup.isFetching ? "確かめています" : "確かめ直す"}
    </button>
  );

  if (state === "unknown") {
    return (
      <Callout tone="warn" title="いまは、初期設定の状態を確かめられません">
        <p>
          キーコンテナーか GitHub
          に、つながりません。少し待って、確かめ直してください。ポータルをデプロイした直後は、権限が効くまで数分かかることがあります。
        </p>
        <p>{again}</p>
      </Callout>
    );
  }

  const created = state === "created" || state === "installed";
  return (
    <>
      {state === "lost" && (
        <Callout tone="danger" title="GitHub に、App が見つかりません">
          <p>
            鍵はキーコンテナーにありますが、GitHub の側で App（{slug}
            ）が削除されています。1 つ目の手順から、作り直してください。
          </p>
        </Callout>
      )}
      {state === "installed" && (
        <Callout title="初期設定は済んでいます">
          <p>
            ポータルは、GitHub App（
            <a href={app_url} target="_blank" rel="noreferrer">
              {slug}
            </a>
            ）として、{repository} を操作します。
          </p>
        </Callout>
      )}
      <ol className="steps">
        <Step number={1} title="GitHub App を作る" done={created}>
          <p>
            ポータルは、GitHub App として、申請を PR にし、基盤のデプロイと削除を起動します。App
            に与える権限は、次のものだけです。ワークフローのファイルを変える権限は、与えません。
          </p>
          <Permissions permissions={setup.data.permissions} />
          <p>
            App
            の秘密鍵は、キーコンテナーに取り込みます。取り込んだ鍵は、ポータルも、人も、取り出せません。ポータルは、署名だけを依頼します。
          </p>
          {!created && (
            <>
              <p>
                下のボタンを押すと、GitHub の画面が開きます。名前を確かめて「Create GitHub
                App」を押すと、この画面に戻ります。
              </p>
              <CreateApp />
            </>
          )}
        </Step>
        <Step
          number={2}
          title="App をリポジトリにインストールする"
          done={state === "installed"}
          waiting={!created}
        >
          {state === "created" && (
            <>
              <p>
                作った App（{slug}）を、{repository} にインストールします。GitHub の画面で「Only
                select repositories」を選び、{repository}{" "}
                だけを選んでください。インストールすると、この画面に戻ります。
              </p>
              {params.has("setup_action") && (
                <p>
                  <strong>まだ、インストールを確かめられていません。</strong>
                  インストールした直後は、少し時間がかかることがあります。「確かめ直す」を押してください。変わらないときは、インストール先に{" "}
                  {repository} を選んだかを確かめてください。
                </p>
              )}
              <p className="steps__actions">
                <a className="button" href={install_url}>
                  GitHub でインストールする
                  <ArrowUpRight size={15} aria-hidden="true" />
                </a>
                {again}
              </p>
            </>
          )}
          {!created && <p>1 つ目の手順が済むと、進められます。</p>}
          {state === "installed" && <p>{repository} にインストールされています。</p>}
        </Step>
      </ol>
    </>
  );
}

function Step({
  number,
  title,
  done,
  waiting = false,
  children,
}: {
  number: number;
  title: string;
  done: boolean;
  waiting?: boolean;
  children: ReactNode;
}) {
  return (
    <li className="steps__item" data-state={done ? "done" : waiting ? "waiting" : "now"}>
      <span className="steps__number" aria-hidden="true">
        {number}
      </span>
      <div className="steps__text">
        <h3 className="steps__title">
          {title}
          {done && (
            <Badge tone="ok" icon={Check}>
              済み
            </Badge>
          )}
        </h3>
        <div className="steps__body">{children}</div>
      </div>
    </li>
  );
}

const ACCESS = { read: "読み取り", write: "読み書き" };

function Permissions({ permissions }: { permissions: Setup["permissions"] }) {
  return (
    <table className="plain">
      <thead>
        <tr>
          <th scope="col">権限</th>
          <th scope="col">範囲</th>
          <th scope="col">使い道</th>
        </tr>
      </thead>
      <tbody>
        {permissions.map(({ name, access, purpose }) => (
          <tr key={name}>
            <th scope="row" className="mono">
              {name}
            </th>
            <td>{ACCESS[access]}</td>
            <td>{purpose}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** GitHub の「App を作る」画面へ送る。App の設定は、フォームに入れて渡す（GitHub の決まり）。 */
function CreateApp() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const start = async () => {
    setBusy(true);
    setError("");
    try {
      const { action, manifest } = await post<Registration>("/api/setup/github-app", {});
      const form = document.createElement("form");
      form.method = "post";
      form.action = action;
      const input = document.createElement("input");
      input.type = "hidden";
      input.name = "manifest";
      input.value = JSON.stringify(manifest);
      form.append(input);
      document.body.append(form);
      form.submit();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "始められませんでした。");
      setBusy(false);
    }
  };

  return (
    <>
      <p className="steps__actions">
        <button type="button" className="button" onClick={start} disabled={busy}>
          GitHub で App を作る
          <ArrowUpRight size={15} aria-hidden="true" />
        </button>
      </p>
      {error && <p role="alert">{error}</p>}
    </>
  );
}
