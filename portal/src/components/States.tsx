// 読み込み中、0 件、失敗の表示。どの画面でも同じ部品を使う。
import { CircleAlert, Inbox, RotateCw } from "lucide-react";
import type { ReactNode } from "react";

export function Loading({
  label = "読み込んでいます",
  rows = 3,
}: {
  label?: string;
  rows?: number;
}) {
  return (
    <div role="status" aria-live="polite">
      <span className="visually-hidden">{label}</span>
      <div className="loading" aria-hidden="true">
        {Array.from({ length: rows }, (_, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: 並びが変わらない飾りなので、位置を鍵にしてよい
          <div key={index} className="skeleton" style={{ height: 72 }} />
        ))}
      </div>
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="state">
      <Inbox className="state__icon" size={28} aria-hidden="true" />
      <p className="state__title">{title}</p>
      {children && <div>{children}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = error instanceof Error ? error.message : "読み込めませんでした。";
  return (
    <div className="state" role="alert">
      <CircleAlert className="state__icon" size={28} aria-hidden="true" />
      <p className="state__title">表示できませんでした</p>
      <p>{message}</p>
      {onRetry && (
        <button type="button" className="button" onClick={onRetry}>
          <RotateCw size={15} aria-hidden="true" />
          もう一度読み込む
        </button>
      )}
    </div>
  );
}
