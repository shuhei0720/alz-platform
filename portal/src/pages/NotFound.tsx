import { Link } from "react-router";
import { Empty } from "../components/States";

export function NotFound() {
  return (
    <div className="page">
      <Empty title="ページが見つかりません">
        <p>URL が変わったか、まだ用意されていない画面です。</p>
        <p style={{ marginTop: 12 }}>
          <Link className="button" to="/">
            ホームへ戻る
          </Link>
        </p>
      </Empty>
    </div>
  );
}
