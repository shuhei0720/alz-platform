import { Link } from "react-router";
import { Empty } from "../components/States";

export function NotFound() {
  return (
    <Empty title="ページが見つかりません">
      <p>URL が変わったか、まだ用意されていない画面です。</p>
      <p>
        <Link className="button" to="/">
          ホームへ戻る
        </Link>
      </p>
    </Empty>
  );
}
