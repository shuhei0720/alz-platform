// 基盤管理者の画面。基盤のデプロイと削除、基盤の設定、推奨事項、調査、定期通知、Entra ID のログ、
// エージェントの利用状況、初期設定（GitHub との連携）。

import { Blocks, ShieldCheck, SlidersHorizontal } from "lucide-react";
import { Link } from "react-router";
import type { Session } from "../api";
import { Empty } from "../components/States";
import { AgentStatsSection, InvestigateSection } from "./AdminAgents";
import { EntraLogsSection } from "./AdminEntraLogs";
import { NotificationsSection } from "./AdminNotifications";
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
            基盤管理者のための画面です。基盤のデプロイと削除を起動し、進み具合を確かめられます。基盤の設定、基盤全体の推奨事項、調査のエージェント、定期通知、Entra
            ID のログ、エージェントの利用状況も、ここから扱います。
          </p>
          <p>
            毎日の仕事と画面の使い方は、<a href="/learn/">基盤管理者の学習ページ</a>
            で、実際の画面の動きとともに確かめられます。
          </p>
        </div>
      </header>
      {!ready && <SetupSection platform={platform} />}
      <PlatformSection platform={platform} />
      <SettingsSection />
      <RecommendationsSection />
      <InvestigateSection />
      <NotificationsSection deployed={platform.deployed} />
      <EntraLogsSection deployed={platform.deployed} />
      <AgentStatsSection />
      {ready && <SetupSection platform={platform} />}
    </>
  );
}

/** 基盤全体の推奨事項。見るのは別の画面、除外するのは申請（FR-SEC-08）。 */
function RecommendationsSection() {
  return (
    <section className="entry" aria-labelledby="recommendations-title">
      <h2 className="entry__title" id="recommendations-title">
        推奨事項
      </h2>
      <p className="entry__note">
        すべてのサブスクリプションで出ている、Defender for Cloud の推奨事項と、基盤全体の適用除外
      </p>
      <div className="entry__body">
        <p>
          推奨事項を、サブスクリプションをまたいでまとめて見られます。承知のうえで受け入れるものは、基盤全体で除外できます（申請になります）。
        </p>
        <p className="steps__actions">
          <Link className="button" to="/admin/recommendations">
            <ShieldCheck size={15} aria-hidden="true" />
            推奨事項を見る
          </Link>
        </p>
      </div>
    </section>
  );
}

/** 基盤の設定。変えるのは、申請として（検査、承認、パイプラインでの適用は、ほかの申請と同じ）。 */
function SettingsSection() {
  return (
    <section className="entry" aria-labelledby="settings-title">
      <h2 className="entry__title" id="settings-title">
        基盤の設定
      </h2>
      <p className="entry__note">
        リージョンとアドレス空間、予算、通知先、定期通知、共通タグ、基盤の構成（プロファイルと部品の切り替え）
      </p>
      <div className="entry__body">
        <p>
          基盤全体の設定は、申請として変えます。検査に通ったあと、承認すると、基盤のパイプラインが
          Azure に適用します。基盤をデプロイする前にも、変えられます（決めてから、デプロイする）。
        </p>
        <p className="steps__actions">
          <Link className="button" to="/requests/new/settings">
            <SlidersHorizontal size={15} aria-hidden="true" />
            基盤の設定を変える
          </Link>
          <Link className="button" to="/requests/new/toggles">
            <Blocks size={15} aria-hidden="true" />
            基盤の構成を変える
          </Link>
          <Link className="button button--ghost" to="/requests/new/reservation">
            アドレスの予約を変える
          </Link>
        </p>
        <p>
          基盤の構成では、プロファイル（free、production）を選び、部品を置くか、どの SKU
          にするかを、項目ごとに変えられます。費用のかかる項目には、何に費用がかかるかが出ます。まだ作っていない部品は、選べません。
        </p>
        <p className="entry__note">
          最上位の管理グループ、テナント、基盤用のサブスクリプション、リポジトリ、請求先は、種まきで決めるもので、ここからは変えられません。変えるときは、リポジトリの
          config/platform.yaml
          を変えて、種まきをやり直します。主リージョンも、種まきの後は変えられません。
        </p>
      </div>
    </section>
  );
}
