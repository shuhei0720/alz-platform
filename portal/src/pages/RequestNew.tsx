// 新しい申請。種類を選び、対象の払い出し（チームの申請では、チーム）を選び、フォームを書いて、出す。
// フォームは、設定のスキーマから作る。はじめに入っているのは、いまの内容。
// 基盤の設定を変える申請（アドレスの予約、基盤の設定）と、新しく作る申請には、対象がない。
import { useQueryClient } from "@tanstack/react-query";
import { Send } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import {
  ApiError,
  type Problem,
  type ProposalView,
  post,
  type RequestForm,
  type RequestItem,
  type RequestKind,
  type Schema,
  type Session,
  useFirewallLedger,
  useProposal,
  useRequestForm,
  useRequestKinds,
  useSubscriptions,
  useTeams,
} from "../api";
import { Callout } from "../components/Callout";
import { fieldId, labelOf, SchemaForm } from "../components/SchemaForm";
import { Empty, ErrorState, Loading } from "../components/States";
import { Bought, EstimatePanel, SkuLists, skuLists } from "./RequestPurchase";
import { closedReason } from "./Requests";

const INQUIRY = {
  key: "inquiry",
  title: "問い合わせ",
  summary: "ここにない申請や、わからないことを、基盤管理者に聞く。",
};

export function RequestNew({ session }: { session: Session }) {
  const { kind } = useParams();
  const [params] = useSearchParams();
  const landingZone = params.get("landing_zone") ?? "";
  const team = params.get("team") ?? "";

  if (!kind) {
    return <KindPicker platform={session.platform} landingZone={landingZone} team={team} />;
  }
  if (kind === INQUIRY.key) return <Inquiry />;
  return (
    <Definition platform={session.platform} kindKey={kind} landingZone={landingZone} team={team} />
  );
}

function Page({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <>
      <p className="crumbs">
        <Link to="/requests">申請</Link> › 新しい申請
      </p>
      <article className="entry">
        <h1 className="entry__title">{title}</h1>
        {note && <p className="entry__note">{note}</p>}
        <div className="entry__body">{children}</div>
      </article>
    </>
  );
}

// --- 種類を選ぶ ------------------------------------------------------------

function KindPicker({
  platform,
  landingZone,
  team,
}: {
  platform: Session["platform"];
  landingZone: string;
  team: string;
}) {
  const kinds = useRequestKinds();
  // 払い出しやチームの画面から来たときは、対象を選んだままにする。
  const targetOf = (kind: RequestKind) => {
    if (kind.new || kind.platform) return "";
    if (kind.team) return team ? `?team=${encodeURIComponent(team)}` : "";
    return landingZone ? `?landing_zone=${encodeURIComponent(landingZone)}` : "";
  };
  const closed = closedReason(platform);
  // 基盤がない間も、基盤の設定を変える申請は、出せる。
  const open = (kinds.data ?? []).filter((kind) => !closedReason(platform, kind.platform));
  return (
    <Page title="新しい申請" note="何を申請するかを、選んでください">
      {closed && (
        <Callout tone="warn" title="いまは、申請を受け付けていません">
          <p>
            {closed} 問い合わせは、できます。
            {open.length > 0 && `${open.map((kind) => kind.title).join("、")}も、申請できます。`}
          </p>
        </Callout>
      )}
      {kinds.isPending ? (
        <Loading label="申請の種類を読み込んでいます" />
      ) : kinds.isError ? (
        <ErrorState error={kinds.error} onRetry={() => kinds.refetch()} />
      ) : (
        <ul className="kinds">
          {kinds.data.map((kind) => (
            <li key={kind.key}>
              {open.includes(kind) ? (
                <Link className="kinds__title" to={`/requests/new/${kind.key}${targetOf(kind)}`}>
                  {kind.title}
                </Link>
              ) : (
                <span className="kinds__title">{kind.title}</span>
              )}
              <span className="kinds__summary">{kind.summary}</span>
            </li>
          ))}
          <li>
            <Link className="kinds__title" to={`/requests/new/${INQUIRY.key}`}>
              {INQUIRY.title}
            </Link>
            <span className="kinds__summary">{INQUIRY.summary}</span>
          </li>
        </ul>
      )}
      <p className="entry__note">
        申請の進み方は、<Link to="/docs/GUIDE-001">利用者ガイド</Link>にあります。
      </p>
    </Page>
  );
}

// --- 設定を変える申請 ------------------------------------------------------

function Definition({
  platform,
  kindKey,
  landingZone,
  team,
}: {
  platform: Session["platform"];
  kindKey: string;
  landingZone: string;
  team: string;
}) {
  const kinds = useRequestKinds();
  if (kinds.isPending) return <Loading label="申請の種類を読み込んでいます" />;
  if (kinds.isError) return <ErrorState error={kinds.error} onRetry={() => kinds.refetch()} />;
  const kind = kinds.data.find((item) => item.key === kindKey);
  if (!kind) {
    return (
      <Empty title="この種類の申請は、ありません">
        <p>
          <Link className="button" to="/requests/new">
            申請の種類を選ぶ
          </Link>
        </p>
      </Empty>
    );
  }
  const closed = closedReason(platform, kind.platform);
  return (
    <Page title={kind.title} note={kind.summary}>
      {closed ? (
        <Callout tone="warn" title="いまは、この申請を受け付けていません">
          <p>
            {closed} <Link to="/requests/new/inquiry">問い合わせ</Link>は、できます。
          </p>
        </Callout>
      ) : kind.new || kind.platform ? (
        <Loaded kind={kind} />
      ) : kind.team ? (
        <TeamTarget kind={kind} chosen={team} />
      ) : (
        <Target kind={kind} chosen={landingZone} />
      )}
    </Page>
  );
}

/** 対象の払い出しを選ぶ。申請できるのは、所有者か共同作成者のロールを持っているものだけ。 */
function Target({ kind, chosen: asked }: { kind: RequestKind; chosen: string }) {
  const subscriptions = useSubscriptions();
  const [, setParams] = useSearchParams();
  const targets = (subscriptions.data ?? []).filter(
    (item) => item.kind === "landing-zone" && item.landing_zone && item.can_request,
  );
  // 申請できないものを指定されても、選んだことにしない。
  const chosen = targets.some((item) => item.landing_zone === asked) ? asked : "";
  const only = targets.length === 1 ? (targets[0]?.landing_zone ?? "") : "";

  // 選べるものが 1 つなら、それにする。
  useEffect(() => {
    if (!chosen && only) setParams({ landing_zone: only }, { replace: true });
  }, [chosen, only, setParams]);

  if (subscriptions.isPending) return <Loading label="サブスクリプションを読み込んでいます" />;
  if (subscriptions.isError) {
    return <ErrorState error={subscriptions.error} onRetry={() => subscriptions.refetch()} />;
  }
  if (targets.length === 0) {
    return (
      <Empty title="申請できるサブスクリプションがありません">
        <p>
          この申請には、対象のサブスクリプションの、所有者か共同作成者のロールが要ります。新しく使い始めるときは、
          <Link to="/requests/new/subscription">サブスクリプションの払い出し</Link>
          を申請してください。
        </p>
      </Empty>
    );
  }
  return (
    <>
      <div className="form__field">
        <label className="form__label" htmlFor="target">
          対象の払い出し
        </label>
        <span className="form__input">
          <select
            id="target"
            value={chosen}
            onChange={(event) => setParams({ landing_zone: event.target.value }, { replace: true })}
          >
            {!chosen && <option value="">選んでください</option>}
            {targets.map((item) => (
              <option key={item.landing_zone} value={item.landing_zone}>
                {item.display_name}（{item.landing_zone}）
              </option>
            ))}
          </select>
        </span>
      </div>
      {chosen && <Loaded key={chosen} kind={kind} landingZone={chosen} />}
    </>
  );
}

/** 対象のチームを選ぶ。申請できるのは、チームの管理者と基盤管理者だけ。 */
function TeamTarget({ kind, chosen: asked }: { kind: RequestKind; chosen: string }) {
  const teams = useTeams();
  const [, setParams] = useSearchParams();
  const targets = (teams.data ?? []).filter((item) => item.manageable);
  const chosen = targets.some((item) => item.name === asked) ? asked : "";
  const only = targets.length === 1 ? (targets[0]?.name ?? "") : "";

  useEffect(() => {
    if (!chosen && only) setParams({ team: only }, { replace: true });
  }, [chosen, only, setParams]);

  if (teams.isPending) return <Loading label="チームを読み込んでいます" />;
  if (teams.isError) return <ErrorState error={teams.error} onRetry={() => teams.refetch()} />;
  if (targets.length === 0) {
    return (
      <Empty title="申請できるチームがありません">
        <p>
          この申請は、チームの管理者と基盤管理者が出せます。新しく作るときは、
          <Link to="/requests/new/team">チームの作成</Link>
          を申請してください。
        </p>
      </Empty>
    );
  }
  return (
    <>
      <div className="form__field">
        <label className="form__label" htmlFor="target">
          対象のチーム
        </label>
        <span className="form__input">
          <select
            id="target"
            value={chosen}
            onChange={(event) => setParams({ team: event.target.value }, { replace: true })}
          >
            {!chosen && <option value="">選んでください</option>}
            {targets.map((item) => (
              <option key={item.name} value={item.name}>
                {item.display_name}（{item.name}）
              </option>
            ))}
          </select>
        </span>
      </div>
      {chosen && <Loaded key={chosen} kind={kind} team={chosen} />}
    </>
  );
}

function Loaded({
  kind,
  landingZone = "",
  team = "",
}: {
  kind: RequestKind;
  landingZone?: string;
  team?: string;
}) {
  const [params] = useSearchParams();
  const form = useRequestForm(kind.key, landingZone, team);
  // エージェントが出した推奨の構成から来たとき（`?proposal=<ID>`）は、それを下書きにする（FR-AGT-09）。
  const proposalId = kind.new ? params.get("proposal") : null;
  const proposal = useProposal(proposalId);
  if (form.isPending || (proposalId && proposal.isPending)) {
    return <Loading label="フォームを読み込んでいます" />;
  }
  if (form.isError) return <ErrorState error={form.error} onRetry={() => form.refetch()} />;
  return (
    <>
      {proposal.isError && (
        <Callout tone="warn" title="推奨の構成を読み込めませんでした">
          <p>{proposal.error.message} フォームは、空のまま書けます。</p>
        </Callout>
      )}
      <Filling
        kind={kind}
        landingZone={landingZone}
        team={team}
        form={form.data}
        proposal={proposal.data ?? null}
      />
    </>
  );
}

function Filling({
  kind,
  landingZone,
  team,
  form,
  proposal,
}: {
  kind: RequestKind;
  landingZone: string;
  team: string;
  form: RequestForm;
  proposal: ProposalView | null;
}) {
  const [params] = useSearchParams();
  const [value, setValue] = useState(() =>
    proposal
      ? { ...form.value, ...proposal.draft }
      : withBenchmark(kind.key, form.value, params.get("mcsb")),
  );
  const [reason, setReason] = useState(() =>
    proposal ? `エージェントへの相談で出た推奨の構成です。${proposal.summary}` : "",
  );
  const sending = useSending(form.schema);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    sending.send({ kind: kind.key, landing_zone: landingZone, team, value, reason });
  };

  const purchase = kind.key === "purchase";
  const zones = (form.existing?.private_dns_zones ?? []) as string[];
  return (
    <form className="form" onSubmit={submit} noValidate>
      {!kind.new && !form.existing && (
        <p className="form__help">
          いまの内容が、入っています。変えたいところだけを、書き換えてください。
        </p>
      )}
      {kind.key === "dns" && (
        <section aria-labelledby="zones-now">
          <h2 className="form__legend" id="zones-now">
            いまあるゾーン
          </h2>
          {zones.length === 0 ? (
            <p className="form__help">まだありません。</p>
          ) : (
            <ul className="ledger__list">
              {zones.map((zone) => (
                <li key={zone} className="mono">
                  {zone}
                </li>
              ))}
            </ul>
          )}
          <p className="form__help">
            ほかの払い出しのゾーンと名前が重ならないかは、<Link to="/ledger/dns">台帳</Link>
            で確かめられます。作られたゾーンのレコードは、Azure ポータルか Azure CLI
            で、自分で登録します。
          </p>
        </section>
      )}
      {kind.key === "firewall" && <CommonRules />}
      {purchase && (
        <>
          <Callout tone="warn" title="承認されると、そのまま買います">
            <p>
              予約は、取り消せない取引です。期間のあいだ使わなくなっても、払い続けます。買ったものは、変えることも消すこともできません。
            </p>
          </Callout>
          <Bought existing={(form.existing?.purchases ?? []) as Record<string, unknown>[]} />
          <SkuLists landingZone={landingZone} value={value} />
        </>
      )}
      {proposal && (
        <Callout title="エージェントが出した、推奨の構成を入れました">
          <p>
            払い出し先、種類、予算（月額の概算の 2 割増し）、VNet
            とサブネットが入っています。責任者や使う人など、残りを書いてから出してください。
            <Link to={`/consult/${proposal.conversation}`}>相談に戻る</Link>
          </p>
        </Callout>
      )}
      {sending.summary}
      <SchemaForm
        schema={form.schema}
        value={value}
        onChange={setValue}
        problems={sending.problems}
        lists={purchase ? skuLists(value) : []}
      />
      {purchase && <EstimatePanel landingZone={landingZone} value={value} />}
      <Reason
        label="申請の理由"
        help="なぜ要るのかを、基盤管理者に伝えます（10 文字以上）。理由と、あなたの名前は、ポータルの中だけに残します。"
        path="/reason"
        value={reason}
        onChange={setReason}
        problems={sending.problems}
      />
      {sending.actions("申請を出す")}
    </form>
  );
}

/** 穴あけの申請の前に、共通ルールで通っている通信を見せる（同じ通信を、申請しなくてよいように）。 */
function CommonRules() {
  const ledger = useFirewallLedger();
  const common = (ledger.data?.rules ?? []).filter((rule) => rule.scope === "common");
  return (
    <section aria-labelledby="common-rules">
      <h2 className="form__legend" id="common-rules">
        共通ルールで、もう通っている通信
      </h2>
      {ledger.isPending ? (
        <p className="form__help">読み込んでいます。</p>
      ) : common.length === 0 ? (
        <p className="form__help">ありません。</p>
      ) : (
        <ul className="ledger__list">
          {common.map((rule) => (
            <li key={rule.name}>
              <span className="mono">{rule.name}</span>: {rule.description}
            </li>
          ))}
        </ul>
      )}
      {ledger.data && !ledger.data.firewall && (
        <p className="form__help">
          この基盤には、いま Azure Firewall がありません（free）。書いたルールは、Azure Firewall
          を置く構成になると効きます。
        </p>
      )}
      <p className="form__help">
        宛先と送信元の詳しい中身は、<Link to="/ledger/firewall">台帳</Link>
        で確かめられます。要らなくなったルールは、「外す」で消せます。
      </p>
    </section>
  );
}

/**
 * 推奨事項から来たとき（`?mcsb=<ポリシーの定義の名前>`）は、その MCSB のポリシーを除外する行を、
 * 足しておく。すでにあれば、足さない。払い出しごと（セキュリティのタブから）は `mcsb` に、
 * 基盤全体（管理の推奨事項から）は `policies` に書く。
 */
function withBenchmark(kind: string, value: Record<string, unknown>, mcsb: string | null) {
  const fields: Record<string, [list: string, key: string]> = {
    exemption: ["exemptions", "mcsb"],
    benchmark: ["benchmark_exemptions", "policies"],
  };
  const field = fields[kind];
  if (!field || !mcsb || !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(mcsb)) {
    return value;
  }
  const [list, key] = field;
  const items = (value[list] ?? []) as Record<string, string[] | undefined>[];
  if (items.some((item) => item[key]?.includes(mcsb))) return value;
  return { ...value, [list]: [...items, { name: `mcsb-${mcsb.slice(0, 8)}`, [key]: [mcsb] }] };
}

// --- 問い合わせ ------------------------------------------------------------

function Inquiry() {
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const sending = useSending(INQUIRY_FIELDS);
  const id = fieldId("/subject");
  const found = sending.problems.filter((problem) => problem.location === "/subject");

  const submit = (event: FormEvent) => {
    event.preventDefault();
    sending.send({ kind: INQUIRY.key, subject, reason: body });
  };

  return (
    <Page title={INQUIRY.title} note={INQUIRY.summary}>
      <form className="form" onSubmit={submit} noValidate>
        {sending.summary}
        <div className="form__field" data-invalid={found.length > 0}>
          <label className="form__label" htmlFor={id}>
            件名
            <span className="form__mark form__mark--required">必須</span>
          </label>
          <span className="form__input">
            <input
              id={id}
              type="text"
              value={subject}
              aria-invalid={found.length > 0 || undefined}
              onChange={(event) => setSubject(event.target.value)}
            />
          </span>
          {found.length > 0 && (
            <p className="form__error">{found.map((problem) => problem.message).join(" / ")}</p>
          )}
        </div>
        <Reason
          label="内容"
          help="聞きたいこと、困っていることを、書いてください（10 文字以上）。基盤管理者が、ここで答えます。"
          path="/body"
          value={body}
          onChange={setBody}
          problems={sending.problems}
        />
        {sending.actions("問い合わせを送る")}
      </form>
    </Page>
  );
}

const INQUIRY_FIELDS: Schema = {
  properties: { subject: { title: "件名" }, body: { title: "内容" } },
};

// --- 送る ------------------------------------------------------------------

/** 自由に書く欄。理由、問い合わせの内容。 */
function Reason({
  label,
  help,
  path,
  value,
  onChange,
  problems,
}: {
  label: string;
  help: string;
  path: string;
  value: string;
  onChange: (value: string) => void;
  problems: Problem[];
}) {
  const id = fieldId(path);
  const found = problems.filter((problem) => problem.location === path);
  return (
    <div className="form__field" data-invalid={found.length > 0}>
      <label className="form__label" htmlFor={id}>
        {label}
        <span className="form__mark form__mark--required">必須</span>
      </label>
      <p className="form__help" id={`${id}-help`}>
        {help}
      </p>
      <span className="form__input">
        <textarea
          id={id}
          rows={4}
          value={value}
          aria-describedby={`${id}-help`}
          aria-invalid={found.length > 0 || undefined}
          onChange={(event) => onChange(event.target.value)}
        />
      </span>
      {found.length > 0 && (
        <p className="form__error">{found.map((problem) => problem.message).join(" / ")}</p>
      )}
    </div>
  );
}

/** 申請を送る。直すところが返ってきたら、まとめて上に出し、そこへ移る。送れたら、その申請の画面へ移る。 */
function useSending(schema: Schema) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [problems, setProblems] = useState<Problem[]>([]);
  const box = useRef<HTMLDivElement>(null);
  const failed = error !== "" || problems.length > 0;

  // 直すところを知らせる箱へ、読み上げと表示の位置を移す。
  // biome-ignore lint/correctness/useExhaustiveDependencies: 送るたびに、移す
  useEffect(() => {
    if (failed) box.current?.focus();
  }, [failed, problems, error]);

  const send = async (body: Record<string, unknown>) => {
    setBusy(true);
    setError("");
    setProblems([]);
    try {
      const sent = await post<RequestItem>("/api/requests", body);
      await client.invalidateQueries({ queryKey: ["requests"] });
      navigate(`/requests/${sent.id}`);
    } catch (failure) {
      if (failure instanceof ApiError && failure.problems.length > 0) setProblems(failure.problems);
      else setError(failure instanceof Error ? failure.message : "送れませんでした。");
      setBusy(false);
    }
  };

  const summary = failed && (
    <div ref={box} tabIndex={-1} role="alert" className="callout callout--danger form__summary">
      <div>
        <p className="callout__title">{error || `直すところが、${problems.length} つあります`}</p>
        {problems.length > 0 && (
          <ul className="callout__body">
            {problems.map((problem) => (
              <li key={`${problem.location} ${problem.message}`}>
                {LABELS[problem.location] ?? (labelOf(schema, problem.location) || "全体")}:{" "}
                {problem.message}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );

  const actions = (label: string) => (
    <p className="steps__actions">
      <button type="submit" className="button" disabled={busy}>
        <Send size={15} aria-hidden="true" />
        {busy ? "送っています" : label}
      </button>
      <Link className="button button--ghost" to="/requests">
        やめる
      </Link>
    </p>
  );

  return { send, problems, summary, actions };
}

// スキーマにない欄の、名前。
const LABELS: Record<string, string> = { "/reason": "申請の理由" };
