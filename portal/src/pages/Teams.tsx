// チーム。一覧と、チーム 1 つの画面（メンバー、使えるサブスクリプション、アプリの登録、変更の履歴）。
// メンバーの追加と削除は、チームの管理者と基盤管理者が、申請なしで行う。
import { useQueryClient } from "@tanstack/react-query";
import { Crown, PenLine, Search, ShieldCheck, UserMinus, UserPlus, Users } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import {
  ApiError,
  type Person,
  post,
  type Role,
  remove,
  type Team,
  useCandidates,
  useTeam,
  useTeams,
} from "../api";
import { Badge } from "../components/Badge";
import { Callout } from "../components/Callout";
import { Confirm } from "../components/Confirm";
import { Empty, ErrorState, Loading } from "../components/States";
import { when } from "./Requests";

/** ユーザーでないメンバーの種類（Graph の @odata.type）。ポータルからは外せない */
const KINDS: Record<string, string> = {
  group: "グループ",
  servicePrincipal: "アプリ",
  device: "デバイス",
  orgContact: "連絡先",
};

const ROLES: Record<Role, string> = {
  owner: "所有者",
  contributor: "共同作成者",
  reader: "閲覧者",
};

const YOU: Record<Team["you"], string> = {
  "team-admin": "チームの管理者",
  "platform-admin": "基盤管理者",
  member: "メンバー",
};

function YouBadge({ you }: { you: Team["you"] }) {
  return (
    <Badge tone={you === "member" ? "neutral" : "info"} icon={you === "member" ? Users : Crown}>
      {YOU[you]}
    </Badge>
  );
}

export function TeamsPage() {
  const teams = useTeams();
  return (
    <>
      <header className="entry">
        <h1 className="entry__title">チーム</h1>
        <div className="entry__body">
          <p>
            チームは、Entra ID
            のセキュリティグループです。払い出しの権限をチームに付けると、メンバー全員に効きます。メンバーは、チームの管理者が、この画面から申請なしで足したり外したりできます。
          </p>
          <p>チームを作ること、チームの管理者やアプリの登録を変えることは、申請で行います。</p>
        </div>
        <p className="entry__foot">
          <Link to="/requests/new/team">
            <PenLine size={13} aria-hidden="true" style={{ verticalAlign: "-2px" }} />{" "}
            チームの作成を申請する
          </Link>
        </p>
      </header>
      {teams.isPending ? (
        <Loading label="チームを読み込んでいます" />
      ) : teams.isError ? (
        <ErrorState error={teams.error} onRetry={() => teams.refetch()} />
      ) : teams.data.length === 0 ? (
        <Empty title="入っているチームは、まだありません">
          <p>チームに入るには、チームの管理者に頼んでください。</p>
        </Empty>
      ) : (
        <ul className="grid" aria-label="チーム">
          {teams.data.map((team) => (
            <li key={team.name}>
              <TeamCard team={team} />
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function TeamCard({ team }: { team: Team }) {
  return (
    <article className="card" aria-label={team.display_name}>
      <div className="card__head">
        <div style={{ minWidth: 0 }}>
          <h2 className="card__title">
            <Link to={`/teams/${team.name}`}>{team.display_name}</Link>
          </h2>
          <p className="card__meta">{team.description || team.name}</p>
        </div>
        <YouBadge you={team.you} />
      </div>
      <dl className="kv">
        <dt>メンバー</dt>
        <dd>{team.group_id ? `${team.members.length} 人` : "グループの作成待ち"}</dd>
        <dt>チームの管理者</dt>
        <dd>{team.admins.map((person) => person.name).join("、")}</dd>
        <dt>サブスクリプション</dt>
        <dd>
          {team.grants.length === 0
            ? "なし"
            : team.grants.map((grant) => grant.display_name).join("、")}
        </dd>
      </dl>
    </article>
  );
}

export function TeamPage() {
  const { name = "" } = useParams();
  const team = useTeam(name);

  if (team.isPending) return <Loading label="チームを読み込んでいます" />;
  if (team.isError) {
    if (team.error instanceof ApiError && team.error.status === 404) {
      return (
        <Empty title="チームが見つかりません">
          <p>名前が違うか、このチームの管理者でもメンバーでもありません。</p>
          <p>
            <Link className="button" to="/teams">
              チームの一覧へ戻る
            </Link>
          </p>
        </Empty>
      );
    }
    return <ErrorState error={team.error} onRetry={() => team.refetch()} />;
  }
  const found = team.data;
  return (
    <>
      <p className="crumbs">
        <Link to="/teams">チーム</Link> › {found.display_name}
      </p>
      <header className="entry">
        <h1 className="entry__title">{found.display_name}</h1>
        <div className="entry__body">
          {found.description && <p>{found.description}</p>}
          <dl className="kv">
            <dt>名前</dt>
            <dd className="mono">{found.name}</dd>
            <dt>Entra ID のグループ</dt>
            <dd className="mono">{found.group_name}</dd>
            <dt>チームの管理者</dt>
            <dd>
              {found.admins.map((person) => (
                <span key={person.upn} style={{ display: "block" }}>
                  {person.name}
                  {person.upn !== person.name && <span className="muted">（{person.upn}）</span>}
                  {!person.id && <span className="muted"> — Entra ID に見つかりません</span>}
                </span>
              ))}
            </dd>
            <dt>あなたの立場</dt>
            <dd>
              <YouBadge you={found.you} />
            </dd>
          </dl>
        </div>
        {found.manageable && (
          <p className="entry__foot">
            <Link to={`/requests/new/team_change?team=${found.name}`}>
              <PenLine size={13} aria-hidden="true" style={{ verticalAlign: "-2px" }} />{" "}
              チームの変更を申請する
            </Link>
            <Link to={`/requests/new/application?team=${found.name}`}>
              <PenLine size={13} aria-hidden="true" style={{ verticalAlign: "-2px" }} />{" "}
              アプリの登録を申請する
            </Link>
          </p>
        )}
      </header>

      {!found.group_id && (
        <Callout tone="warn" title="グループの作成を待っています">
          <p>
            このチームの Entra ID
            のグループは、まだありません。チームを足した申請が適用されると、メンバーを足せるようになります。
          </p>
        </Callout>
      )}

      <Members team={found} />
      <Grants team={found} />
      <Applications team={found} />
      <History team={found} />
    </>
  );
}

function Members({ team }: { team: Team }) {
  const client = useQueryClient();
  const [leaving, setLeaving] = useState<Person | null>(null);
  const changed = (next: Team) => {
    client.setQueryData(["teams", team.name], next);
    client.invalidateQueries({ queryKey: ["teams"], exact: true });
  };
  return (
    <section className="entry" aria-labelledby="members-title">
      <h2 className="entry__title" id="members-title">
        メンバー
      </h2>
      <p className="entry__note">
        {team.group_id ? `${team.members.length} 人` : "グループの作成待ち"}
        。メンバーに、下の「使えるサブスクリプション」のロールが付きます。
      </p>
      <div className="entry__body">
        {team.manageable && team.group_id && <AddMember team={team} onAdded={changed} />}
        {team.members.length === 0 ? (
          <p>メンバーは、まだいません。</p>
        ) : (
          <table className="plain stack" aria-label="メンバー">
            <thead>
              <tr>
                <th scope="col">名前</th>
                <th scope="col">サインインの名前</th>
                {team.manageable && (
                  <th scope="col">
                    <span className="visually-hidden">操作</span>
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {team.members.map((person) => (
                <tr key={person.id}>
                  <th scope="row" className="plain__wrap">
                    {person.name}
                    {person.kind !== "user" && (
                      <span className="muted">（{KINDS[person.kind] ?? person.kind}）</span>
                    )}
                  </th>
                  <td data-label="サインインの名前" className="mono">
                    {person.upn || "—"}
                  </td>
                  {team.manageable && (
                    <td data-label="操作">
                      {person.kind === "user" && (
                        <button
                          type="button"
                          className="button button--ghost"
                          onClick={() => setLeaving(person)}
                          aria-label={`${person.name} を外す`}
                        >
                          <UserMinus size={15} aria-hidden="true" />
                          外す
                        </button>
                      )}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {leaving && (
        <Confirm
          title={`${leaving.name} をチームから外しますか`}
          submit="外す"
          busyLabel="外しています"
          danger
          onSubmit={async () => {
            changed(
              await remove<Team>(
                `/api/teams/${encodeURIComponent(team.name)}/members/${leaving.id}`,
              ),
            );
            setLeaving(null);
          }}
          onClose={() => setLeaving(null)}
        >
          <p>
            このチームに付いているサブスクリプションのロールが、この人から外れます。Azure
            に反映されるまで、数分かかることがあります。
          </p>
        </Confirm>
      )}
    </section>
  );
}

function AddMember({ team, onAdded }: { team: Team; onAdded: (team: Team) => void }) {
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const candidates = useCandidates(team.name, text);
  const members = new Set(team.members.map((person) => person.id));

  const add = async (person: Person) => {
    setBusy(person.id);
    setError("");
    try {
      onAdded(await post<Team>(`/api/teams/${encodeURIComponent(team.name)}/members`, person));
      setText("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "足せませんでした。");
    } finally {
      setBusy("");
    }
  };
  const searched = text.trim().length >= 2;
  return (
    <search className="team-search" aria-label="メンバーに足す人を探す">
      <label className="field">
        <Search size={15} aria-hidden="true" className="field__icon" />
        <span className="visually-hidden">名前かサインインの名前</span>
        <input
          type="search"
          value={text}
          placeholder="足す人の名前かサインインの名前（2 文字から）"
          onChange={(event) => setText(event.target.value)}
        />
      </label>
      {error && (
        <p role="alert" className="form__error">
          {error}
        </p>
      )}
      {searched &&
        (candidates.isPending ? (
          <p className="muted">探しています</p>
        ) : candidates.isError ? (
          <p role="alert" className="form__error">
            {candidates.error.message}
          </p>
        ) : candidates.data.length === 0 ? (
          <p className="muted">見つかりません。テナントにいない人は、下から申請してください。</p>
        ) : (
          <ul className="team-search__results" aria-label="見つかった人">
            {candidates.data.map((person) => (
              <li key={person.id}>
                <span>
                  {person.name} <span className="muted mono">{person.upn}</span>
                </span>
                {members.has(person.id) ? (
                  <Badge tone="ok" icon={ShieldCheck}>
                    メンバー
                  </Badge>
                ) : (
                  <button
                    type="button"
                    className="button"
                    disabled={busy !== ""}
                    onClick={() => add(person)}
                    aria-label={`${person.name} を足す`}
                  >
                    <UserPlus size={15} aria-hidden="true" />
                    {busy === person.id ? "足しています" : "足す"}
                  </button>
                )}
              </li>
            ))}
          </ul>
        ))}
      <p className="muted">
        テナントにいない人は、
        <Link to={`/requests/new/account?team=${team.name}`}>アカウントの作成</Link>
        を申請します。承認されると、申請した人がはじめのパスワードを受け取り、その人はチームに入ります。
      </p>
    </search>
  );
}

function Grants({ team }: { team: Team }) {
  return (
    <section className="entry" aria-labelledby="grants-title">
      <h2 className="entry__title" id="grants-title">
        使えるサブスクリプション
      </h2>
      <p className="entry__note">払い出しの定義で、このチームにロールを付けているもの</p>
      <div className="entry__body">
        {team.grants.length === 0 ? (
          <p>まだありません。払い出しの「権限の付与」の申請で、チームを選ぶと付けられます。</p>
        ) : (
          <table className="plain stack" aria-label="使えるサブスクリプション">
            <thead>
              <tr>
                <th scope="col">払い出し</th>
                <th scope="col">ロール</th>
              </tr>
            </thead>
            <tbody>
              {team.grants.map((grant) => (
                <tr key={`${grant.landing_zone}/${grant.role}`}>
                  <th scope="row" className="plain__wrap">
                    {grant.display_name}
                  </th>
                  <td data-label="ロール">{ROLES[grant.role]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}

function Applications({ team }: { team: Team }) {
  return (
    <section className="entry" aria-labelledby="applications-title">
      <h2 className="entry__title" id="applications-title">
        アプリの登録
      </h2>
      <p className="entry__note">
        シークレットのないアプリの登録。足す、変えるのは申請（チームの管理者と基盤管理者）
      </p>
      <div className="entry__body">
        {team.applications.length === 0 ? (
          <p>ありません。</p>
        ) : (
          team.applications.map((application) => (
            <article key={application.name} className="card" aria-label={application.display_name}>
              <h3 className="card__title">{application.display_name}</h3>
              <dl className="kv">
                <dt>名前</dt>
                <dd className="mono">{application.name}</dd>
                <dt>クライアント ID</dt>
                <dd className="mono">{application.client_id || "まだ作られていません"}</dd>
                <dt>アプリとして動けるもの</dt>
                <dd>
                  {application.credentials.length === 0
                    ? "なし"
                    : application.credentials.map((item) => (
                        <span key={item} style={{ display: "block" }}>
                          {item}
                        </span>
                      ))}
                </dd>
                {application.redirect_uris.length > 0 && (
                  <>
                    <dt>サインインの後に戻る URL</dt>
                    <dd className="mono">
                      {application.redirect_uris.map((uri) => (
                        <span key={uri} style={{ display: "block", overflowWrap: "anywhere" }}>
                          {uri}
                        </span>
                      ))}
                    </dd>
                  </>
                )}
              </dl>
            </article>
          ))
        )}
      </div>
    </section>
  );
}

function History({ team }: { team: Team }) {
  return (
    <section className="entry" aria-labelledby="history-title">
      <h2 className="entry__title" id="history-title">
        メンバーの変更の履歴
      </h2>
      <p className="entry__note">このポータルで行ったもの。新しい順</p>
      <div className="entry__body">
        {team.history.length === 0 ? (
          <p>まだありません。</p>
        ) : (
          <table className="plain stack" aria-label="メンバーの変更の履歴">
            <thead>
              <tr>
                <th scope="col">いつ</th>
                <th scope="col">だれが</th>
                <th scope="col">何を</th>
              </tr>
            </thead>
            <tbody>
              {team.history.map((change) => (
                <tr key={`${change.at}/${change.person}/${change.action}`}>
                  <th scope="row">{when(change.at)}</th>
                  <td data-label="だれが">{change.who}</td>
                  <td data-label="何を" className="plain__wrap">
                    {change.person} を{change.action === "added" ? "足した" : "外した"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
