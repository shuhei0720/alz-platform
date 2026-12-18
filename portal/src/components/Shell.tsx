// 全体の枠。左のメニュー、見ている人、見本のデータの帯。
import { BookOpen, FlaskConical, House, LogOut, type LucideIcon, Menu, X } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { type Demo, post, type Session } from "../api";

type Item = { to: string; label: string; icon: LucideIcon; end?: boolean };

const ITEMS: Item[] = [
  { to: "/", label: "ホーム", icon: House, end: true },
  { to: "/docs", label: "文書", icon: BookOpen },
];

export function Shell({ session, children }: { session: Session; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const location = useLocation();

  // 画面を移ったら、たたんだメニューを閉じる。
  // biome-ignore lint/correctness/useExhaustiveDependencies: 場所が変わったときにだけ閉じる
  useEffect(() => setOpen(false), [location.pathname]);

  useEffect(() => {
    if (!open) return;
    const close = (event: KeyboardEvent) => event.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);

  return (
    <>
      <a className="skip-link" href="#content">
        本文へ移動
      </a>
      <div className="shell">
        <header className="topbar">
          <Brand name={session.platform.name} />
          <button
            type="button"
            className="button button--icon"
            aria-label="メニューを開く"
            aria-expanded={open}
            aria-controls="sidebar"
            onClick={() => setOpen(true)}
          >
            <Menu size={20} aria-hidden="true" />
          </button>
        </header>

        {open && (
          <button
            type="button"
            className="scrim"
            aria-label="メニューを閉じる"
            onClick={() => setOpen(false)}
          />
        )}

        <aside id="sidebar" className="sidebar" data-open={open}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "start" }}>
            <Brand name={session.platform.name} />
            {open && (
              <button
                type="button"
                className="button button--ghost button--icon"
                aria-label="メニューを閉じる"
                onClick={() => setOpen(false)}
              >
                <X size={18} aria-hidden="true" />
              </button>
            )}
          </div>
          <nav className="nav" aria-label="メニュー">
            {ITEMS.map(({ to, label, icon: Icon, end }) => (
              <NavLink key={to} to={to} end={end} className="nav__link">
                <Icon size={18} aria-hidden="true" />
                {label}
              </NavLink>
            ))}
          </nav>
          <div className="sidebar__foot">
            <Who session={session} />
          </div>
        </aside>

        <div className="main">
          {session.demo && <DemoBar demo={session.demo} />}
          <main id="content" tabIndex={-1}>
            {children}
          </main>
        </div>
      </div>
    </>
  );
}

function Brand({ name }: { name: string }) {
  return (
    <Link to="/" className="brand">
      <span className="brand__mark" aria-hidden="true">
        <svg viewBox="0 0 32 32" width="20" height="20" role="presentation">
          <path d="M6 23.5 16 7l10 16.5h-5.2L16 15.4l-4.8 8.1z" fill="currentColor" />
        </svg>
      </span>
      <span className="brand__name">
        セルフサービスポータル
        <span className="brand__sub">{name}</span>
      </span>
    </Link>
  );
}

function Who({ session }: { session: Session }) {
  const { user, demo } = session;
  return (
    <div className="who">
      <span className="who__avatar" aria-hidden="true">
        {user.name.slice(0, 1)}
      </span>
      <span className="who__text">
        <span className="who__name" title={user.email}>
          {user.name}
        </span>
        <span className="who__role">{user.admin ? "基盤管理者" : "利用者"}</span>
      </span>
      {!demo && (
        <a
          className="button button--ghost button--icon"
          href="/.auth/logout"
          aria-label="サインアウト"
          title="サインアウト"
        >
          <LogOut size={17} aria-hidden="true" />
        </a>
      )}
    </div>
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
      <span className="demobar__title">
        <FlaskConical size={15} aria-hidden="true" />
        見本のデータで表示しています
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
  );
}
