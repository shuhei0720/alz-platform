// 全体の枠。上から、題字の帯、メニュー、記事とサイドバー、奥付。昔のブログの並び。
import { CircleCheck, CircleDashed, FlaskConical, Menu, Search, X } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Link, NavLink, useLocation, useNavigate, useNavigationType } from "react-router";
import { type Demo, post, type Session, useDocuments } from "../api";
import { KINDS } from "../kinds";
import { Badge } from "./Badge";
import { Module, SearchText, SideSlot } from "./Frame";

const ITEMS = [
  { to: "/", label: "ホーム", end: true },
  { to: "/diagram", label: "構成図" },
  { to: "/ledger", label: "台帳" },
  { to: "/costs", label: "費用" },
  { to: "/addresses", label: "IP アドレス" },
  { to: "/teams", label: "チーム" },
  { to: "/requests", label: "申請" },
  { to: "/consult", label: "相談" },
  { to: "/docs", label: "文書" },
  { to: "/admin", label: "管理", admin: true },
];

export function Shell({ session, children }: { session: Session; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const location = useLocation();
  const navigate = useNavigate();

  const navigation = useNavigationType();

  // 画面を移ったら、たたんだメニューを閉じる。
  // biome-ignore lint/correctness/useExhaustiveDependencies: 場所が変わったときにだけ閉じる
  useEffect(() => setOpen(false), [location.pathname]);

  // 画面を移ったら、先頭から見せる。戻る・進むでは、ブラウザーが前の位置に戻す。
  // 文書の中の見出しへのリンク（#）では、その見出しへ移る。同じ画面の中の切り替え（タブなど）では、動かさない。
  // biome-ignore lint/correctness/useExhaustiveDependencies: 画面が変わったときにだけ動かす
  useEffect(() => {
    if (navigation !== "POP" && !location.hash) window.scrollTo({ top: 0 });
  }, [location.pathname]);

  // 探した結果は、文書の一覧の場所に出す。そこから文書を開いたり、ほかへ移ったりしたら、探すのを終える。
  useEffect(() => {
    if (location.pathname !== "/docs" || location.hash) setText("");
  }, [location.pathname, location.hash]);

  useEffect(() => {
    if (!open) return;
    const close = (event: KeyboardEvent) => event.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);

  const search = (value: string) => {
    setText(value);
    if (location.pathname !== "/docs" || location.hash) navigate("/docs");
  };

  return (
    <>
      <a className="skip-link" href="#content">
        本文へ移動
      </a>
      {session.demo && <DemoBar demo={session.demo} />}
      <div className="site">
        {/* 幅の狭い画面では、この 2 つを画面の上に残す（layout.css）。 */}
        <div className="masthead">
          <header className="banner">
            <Link to="/" className="banner__title">
              <span className="banner__mark" aria-hidden="true">
                <svg viewBox="0 0 32 32" width="20" height="20" role="presentation">
                  <path d="M6 23.5 16 7l10 16.5h-5.2L16 15.4l-4.8 8.1z" fill="currentColor" />
                </svg>
              </span>
              セルフサービスポータル
            </Link>
            <p className="banner__sub">{session.platform.name} ── Azure を使う人のための窓口</p>
            <button
              type="button"
              className="banner__menu"
              aria-label={open ? "メニューを閉じる" : "メニューを開く"}
              aria-expanded={open}
              aria-controls="menu"
              onClick={() => setOpen(!open)}
            >
              {open ? <X size={20} aria-hidden="true" /> : <Menu size={20} aria-hidden="true" />}
            </button>
          </header>

          <nav id="menu" className="gnav" aria-label="メニュー" data-open={open}>
            <div className="gnav__links">
              {ITEMS.filter((item) => !item.admin || session.user.admin).map(
                ({ to, label, end }) => (
                  <NavLink key={to} to={to} end={end} className="gnav__link">
                    {label}
                  </NavLink>
                ),
              )}
            </div>
            <search className="gnav__search">
              <label className="field">
                <Search className="field__icon" size={15} aria-hidden="true" />
                <span className="visually-hidden">文書を探す</span>
                <input
                  type="search"
                  placeholder="文書を探す"
                  value={text}
                  onChange={(event) => search(event.target.value)}
                />
              </label>
            </search>
          </nav>
        </div>

        <div className="columns">
          <main id="content" tabIndex={-1}>
            <SideSlot value={slot}>
              <SearchText value={text}>{children}</SearchText>
            </SideSlot>
          </main>
          <aside className="side" aria-label="サイドバー">
            <Profile session={session} />
            <Platform platform={session.platform} />
            <Categories />
            <div ref={setSlot} className="side__slot" />
          </aside>
        </div>

        <footer className="footer">
          <span>
            このポータルと基盤のソース:{" "}
            <a
              href={`https://github.com/${session.platform.repository}`}
              target="_blank"
              rel="noreferrer"
            >
              {session.platform.repository}
            </a>
          </span>
          <button
            type="button"
            className="button button--ghost"
            onClick={() => window.scrollTo({ top: 0 })}
          >
            ▲ ページの先頭へ
          </button>
        </footer>
      </div>
    </>
  );
}

function Profile({ session }: { session: Session }) {
  const { user, demo } = session;
  return (
    <Module title="プロフィール">
      <div className="profile">
        <span className="profile__picture" aria-hidden="true">
          {user.name.slice(0, 1)}
        </span>
        <div className="profile__text">
          <p className="profile__name" title={user.email}>
            {user.name}
          </p>
          <p className="profile__role">{user.admin ? "基盤管理者" : "利用者"}</p>
        </div>
      </div>
      {!demo && (
        <p className="module__more">
          <a href="/.auth/logout">サインアウト</a>
        </p>
      )}
    </Module>
  );
}

function Platform({ platform }: { platform: Session["platform"] }) {
  return (
    <Module title="基盤の状態">
      <dl className="kv">
        <dt>名前</dt>
        <dd>{platform.name}</dd>
        <dt>構成</dt>
        <dd className="mono">{platform.profile}</dd>
        <dt>状態</dt>
        <dd>
          {platform.operation ? (
            <Badge tone="info" icon={CircleDashed}>
              {platform.operation.action === "destroy" ? "削除中" : "デプロイ中"}
            </Badge>
          ) : platform.deployed ? (
            <Badge tone="ok" icon={CircleCheck}>
              デプロイ済み
            </Badge>
          ) : (
            <Badge tone="warn" icon={CircleDashed}>
              未デプロイ
            </Badge>
          )}
        </dd>
      </dl>
    </Module>
  );
}

/** 文書の種類と、その数。押すと、文書の一覧の、その種類のところへ移る。 */
function Categories() {
  const documents = useDocuments();
  if (!documents.data) return null;
  const counted = KINDS.map((item) => ({
    ...item,
    count: documents.data.filter((document) => document.kind === item.kind).length,
  })).filter((item) => item.count > 0);
  if (counted.length === 0) return null;
  return (
    <Module title="カテゴリー" nav>
      <ul className="module__list">
        {counted.map(({ kind, label, count }) => (
          <li key={kind}>
            <Link to={`/docs#${kind}`}>{label}</Link> ({count})
          </li>
        ))}
      </ul>
    </Module>
  );
}

/** 見本のデータで動いているときの帯。役と、基盤の状態を切り替える。 */
function DemoBar({ demo }: { demo: Demo }) {
  const choosePersona = (key: string) => {
    // biome-ignore lint/suspicious/noDocumentCookie: 見本のデータのときだけ使う。Cookie Store API は対応していないブラウザーがある
    document.cookie = `${demo.persona_cookie}=${key}; path=/; SameSite=Lax`;
    window.location.assign("/");
  };
  const chooseState = async (key: string) => {
    await post("/api/demo/state", { state: key });
    window.location.reload();
  };

  return (
    <div className="demobar" role="note">
      <div className="demobar__inner">
        <span className="demobar__title">
          <FlaskConical size={15} aria-label="見本のデータ" />
          <span>見本のデータで表示しています</span>
        </span>
        <label>
          役
          <select
            aria-label="役"
            value={demo.persona}
            onChange={(event) => choosePersona(event.target.value)}
          >
            {demo.personas.map((persona) => (
              <option key={persona.key} value={persona.key}>
                {persona.name}（{persona.label}）
              </option>
            ))}
          </select>
        </label>
        <label>
          基盤
          <select
            aria-label="基盤"
            value={demo.state}
            onChange={(event) => chooseState(event.target.value)}
          >
            {demo.states.map((state) => (
              <option key={state.key} value={state.key}>
                {state.label}
              </option>
            ))}
          </select>
        </label>
      </div>
    </div>
  );
}
