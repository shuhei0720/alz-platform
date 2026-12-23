// リポジトリをつなぐ。ひな形から作り、GitHub App を作って入れ、使うリポジトリを選ぶ。
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { get, post, type Registration } from "../api";
import { Callout } from "../components/Callout";
import { defineText, useText } from "../i18n";
import { STATE_KEY } from "./SetupApp";
import type { Repository, SetupState } from "./types";

const TEXT = defineText(
  {
    connected: "つないだリポジトリ: ",
    change: "選び直す",
    create: "1. あなたのリポジトリを作る",
    createBody:
      "この基盤のひな形から、あなたの GitHub に、リポジトリを作ります。もう作ってあれば、次へ進んでください。",
    createButton: "GitHub でリポジトリを作る",
    visibility: "公開（Public）と非公開（Private）",
    visibilityBody:
      "GitHub の無料のプランでは、公開（Public）を選んでください。「main」の保護と、デプロイの前の承認は、非公開のリポジトリでは有料のプランが要ります。公開すると、設定のファイル（サブスクリプションの ID、通知先のメールアドレスなど）は、誰でも読めます。",
    app: "2. GitHub App を作る",
    appBody:
      "ポータルが、申請をプルリクエストにし、デプロイを始めるのに使います。GitHub の画面で、緑のボタンを押すだけです。",
    owner: "リポジトリの持ち主",
    personal: "個人",
    organization: "組織（Organization）",
    organizationName: "組織の名前",
    appButton: "GitHub App を作る",
    appDone: (slug: string) => `作りました（${slug}）。`,
    appAgain: "作り直す",
    install: "3. GitHub App を、リポジトリに入れる",
    installBody:
      "GitHub の画面で「Only select repositories」を選び、作ったリポジトリだけを選んで「Install」を押します。",
    installButton: "GitHub で入れる",
    choose: "4. 使うリポジトリを選ぶ",
    none: "まだ、どのリポジトリにも入っていません。",
    use: (name: string) => `${name} を使う`,
    busy: "読んでいます",
    failed: "できませんでした。",
    refresh: "もう一度確かめる",
  },
  {
    connected: "Connected repository: ",
    change: "Choose again",
    create: "1. Create your repository",
    createBody:
      "Create a repository in your GitHub account from the template of this platform. If you already have one, move on.",
    createButton: "Create the repository on GitHub",
    visibility: "Public or private",
    visibilityBody:
      "On GitHub's free plan, choose Public. Protecting the main branch and approvals before a deployment need a paid plan in a private repository. In a public repository, anyone can read the configuration files (subscription IDs, notification email addresses, and so on).",
    app: "2. Create a GitHub App",
    appBody:
      "The portal uses it to turn requests into pull requests and to start deployments. Just choose the green button on GitHub.",
    owner: "Owner of the repository",
    personal: "Personal account",
    organization: "Organization",
    organizationName: "Organization name",
    appButton: "Create the GitHub App",
    appDone: (slug: string) => `Created (${slug}).`,
    appAgain: "Create another",
    install: "3. Install the GitHub App on the repository",
    installBody:
      "On GitHub, choose Only select repositories, select only the repository you created, and choose Install.",
    installButton: "Install on GitHub",
    choose: "4. Choose the repository",
    none: "It is not installed on any repository yet.",
    use: (name: string) => `Use ${name}`,
    busy: "Reading",
    failed: "Could not do this.",
    refresh: "Check again",
  },
);

export function RepositoryStep({ state }: { state: SetupState }) {
  const text = useText(TEXT);
  const [changing, setChanging] = useState(false);
  const { app, repository, run } = state;
  if (repository && !changing) {
    return (
      <p className="steps__actions">
        <span>
          {text.connected}
          <a href={repository.url} target="_blank" rel="noreferrer">
            {repository.name}
          </a>
        </span>
        {!run && (
          <button type="button" className="button button--ghost" onClick={() => setChanging(true)}>
            {text.change}
          </button>
        )}
      </p>
    );
  }
  const [owner, name] = (state.template ?? "").split("/");
  const create = new URLSearchParams({
    template_owner: owner ?? "",
    template_name: name ?? "",
    name: name ?? "",
    visibility: "public",
  });
  return (
    <>
      <section>
        <h3>{text.create}</h3>
        <p>{text.createBody}</p>
        <Callout title={text.visibility}>
          <p>{text.visibilityBody}</p>
        </Callout>
        <p className="steps__actions">
          <a
            className={app ? "button button--ghost" : "button"}
            href={`https://github.com/new?${create}`}
            target="_blank"
            rel="noreferrer"
          >
            {text.createButton}
          </a>
        </p>
      </section>
      <section>
        <h3>{text.app}</h3>
        {app ? (
          <p>{text.appDone(app.slug)}</p>
        ) : (
          <>
            <p>{text.appBody}</p>
            <CreateApp />
          </>
        )}
      </section>
      {app && (
        <>
          <section>
            <h3>{text.install}</h3>
            <p>{text.installBody}</p>
            <p className="steps__actions">
              <a className="button" href={app.install_url}>
                {text.installButton}
              </a>
            </p>
          </section>
          <section>
            <h3>{text.choose}</h3>
            <Choose onChosen={() => setChanging(false)} />
          </section>
        </>
      )}
    </>
  );
}

/** GitHub へ、App の設定をフォームで送る。GitHub の画面へ移る。 */
function CreateApp() {
  const text = useText(TEXT);
  const [organization, setOrganization] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const start = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const { action, manifest } = await post<Registration>("/api/github/app", {
        organization: organization ?? "",
      });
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
      setError(failure instanceof Error ? failure.message : text.failed);
      setBusy(false);
    }
  };

  return (
    <form className="form" onSubmit={start}>
      <fieldset className="form__group">
        <legend className="form__legend">{text.owner}</legend>
        <div className="form__choices">
          <label className="form__check">
            <input
              type="radio"
              name="owner"
              checked={organization === null}
              onChange={() => setOrganization(null)}
            />
            {text.personal}
          </label>
          <label className="form__check">
            <input
              type="radio"
              name="owner"
              checked={organization !== null}
              onChange={() => setOrganization("")}
            />
            {text.organization}
          </label>
        </div>
        {organization !== null && (
          <label className="form__field">
            <span className="form__label">{text.organizationName}</span>
            <span className="form__input">
              <input
                value={organization}
                required
                maxLength={39}
                onChange={(event) => setOrganization(event.target.value)}
              />
            </span>
          </label>
        )}
      </fieldset>
      {error && (
        <p role="alert" className="form__error">
          {error}
        </p>
      )}
      <p className="steps__actions">
        <button type="submit" className="button" disabled={busy}>
          {text.appButton}
        </button>
      </p>
    </form>
  );
}

function Choose({ onChosen }: { onChosen: () => void }) {
  const text = useText(TEXT);
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const repositories = useQuery({
    queryKey: ["repositories"],
    queryFn: () => get<Repository[]>("/api/repositories"),
  });
  const found = repositories.data ?? [];

  const choose = async (repository: Repository) => {
    setBusy(true);
    setError("");
    try {
      const next = await post<SetupState>("/api/repository", { id: repository.id });
      onChosen();
      queryClient.removeQueries({ queryKey: ["options"] });
      queryClient.setQueryData(STATE_KEY, next);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : text.failed);
      setBusy(false);
    }
  };

  return (
    <>
      {repositories.isSuccess && found.length === 0 && <p>{text.none}</p>}
      <p className="steps__actions">
        {found.map((repository) => (
          <button
            key={repository.id}
            type="button"
            className="button"
            disabled={busy}
            onClick={() => void choose(repository)}
          >
            {busy ? text.busy : text.use(repository.name)}
          </button>
        ))}
        <button
          type="button"
          className="button button--ghost"
          disabled={repositories.isFetching}
          onClick={() => void repositories.refetch()}
        >
          {text.refresh}
        </button>
      </p>
      {(error || repositories.error) && (
        <p role="alert" className="form__error">
          {error || repositories.error?.message}
        </p>
      )}
    </>
  );
}
