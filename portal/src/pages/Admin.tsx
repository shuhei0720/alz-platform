// 基盤管理者の画面。基盤のデプロイと削除、初期設定（GitHub との連携）。

import { Link } from "react-router";
import type { Session } from "../api";
import { Empty } from "../components/States";
import { PlatformSection } from "./AdminPlatform";
import { SetupSection } from "./AdminSetup";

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
  const { platform } = session;
  // 初期設定が済むまでは、それを先に出す。済んだら、ふだん使う、基盤のデプロイと削除を先に出す。
  const ready = platform.github_app === "installed" && platform.main_protected !== false;
  return (
    <>
      <header className="entry">
        <h1 className="entry__title">管理</h1>
        <div className="entry__body">
          <p>
            基盤管理者のための画面です。基盤のデプロイと削除を起動し、進み具合を確かめられます。
          </p>
        </div>
      </header>
      {!ready && <SetupSection platform={platform} />}
      <PlatformSection platform={platform} />
      {ready && <SetupSection platform={platform} />}
    </>
  );
}
