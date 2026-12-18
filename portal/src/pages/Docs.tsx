import { CalendarDays, Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { NavLink, useLocation, useParams } from "react-router";
import {
  type DocumentKind,
  type DocumentSummary,
  type Session,
  useDocument,
  useDocumentSearch,
  useDocuments,
} from "../api";
import { Badge } from "../components/Badge";
import { Markdown } from "../components/Markdown";
import { Empty, ErrorState, Loading } from "../components/States";

// 読む人の多い順に並べる。
const KINDS: { kind: DocumentKind; label: string; note: string }[] = [
  { kind: "guide", label: "利用者ガイド", note: "申請の手順、ネットワークとポリシーの決まり" },
  { kind: "operations", label: "運用手順", note: "初期設定、デプロイと削除、日々の運用" },
  { kind: "design", label: "設計", note: "基盤とポータルの設計" },
  { kind: "requirements", label: "要件", note: "この基盤が満たすこと" },
  { kind: "decision", label: "設計判断の記録", note: "なぜそう決めたか" },
];

const STATUS: Record<string, { label: string; tone: "ok" | "neutral" | "warn" }> = {
  approved: { label: "承認済み", tone: "ok" },
  draft: { label: "作成中", tone: "neutral" },
  superseded: { label: "廃止", tone: "warn" },
};

export function Docs({ session }: { session: Session }) {
  const { id } = useParams();
  const documents = useDocuments();
  const [text, setText] = useState("");
  const search = useDocumentSearch(text);

  return (
    <div className="page page--wide">
      {!id && (
        <header className="page__head">
          <div>
            <h1 className="page__title">文書</h1>
            <p className="page__lead">
              基盤の決まり、使い方、設計を調べられます。リポジトリで管理している文書と同じ内容です。
            </p>
          </div>
        </header>
      )}

      <div className="docs" data-reading={Boolean(id)}>
        <nav className="docs__list" aria-label="文書の一覧">
          <label className="field">
            <Search className="field__icon" size={16} aria-hidden="true" />
            <span className="visually-hidden">文書を探す</span>
            <input
              type="search"
              placeholder="文書を探す"
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
          </label>

          {documents.isPending && <Loading label="文書を読み込んでいます" rows={1} />}
          {documents.isError && (
            <ErrorState error={documents.error} onRetry={() => documents.refetch()} />
          )}
          {documents.data &&
            (text.trim() ? (
              <Hits hits={search.data} pending={search.isPending} />
            ) : (
              <Groups documents={documents.data} />
            ))}
        </nav>

        <div>
          {id ? (
            <Reader id={id} index={documents.data ?? []} repository={session.platform.repository} />
          ) : (
            <Overview documents={documents.data ?? []} />
          )}
        </div>
      </div>
    </div>
  );
}

function Groups({ documents }: { documents: DocumentSummary[] }) {
  return (
    <>
      {KINDS.map(({ kind, label }) => {
        const items = documents.filter((document) => document.kind === kind);
        if (items.length === 0) return null;
        return (
          <section className="docs__group" key={kind} aria-label={label}>
            <h2 className="docs__group-title">{label}</h2>
            {items.map((document) => (
              <NavLink key={document.id} to={`/docs/${document.id}`} className="docs__item">
                <span className="docs__item-id">{document.id}</span>
                {document.title}
              </NavLink>
            ))}
          </section>
        );
      })}
    </>
  );
}

function Hits({
  hits,
  pending,
}: {
  hits: (DocumentSummary & { snippet: string })[] | undefined;
  pending: boolean;
}) {
  if (!hits) return pending ? <Loading label="探しています" rows={1} /> : null;
  if (hits.length === 0) {
    return (
      <p className="docs__group" style={{ padding: "0 10px", color: "var(--text-2)" }}>
        見つかりませんでした。言葉を変えて試してください。
      </p>
    );
  }
  return (
    <section className="docs__group" aria-label="見つかった文書">
      <h2 className="docs__group-title">{hits.length} 件</h2>
      {hits.map((hit) => (
        <NavLink key={hit.id} to={`/docs/${hit.id}`} className="docs__item">
          <span className="docs__item-id">{hit.id}</span>
          {hit.title}
          <span className="docs__snippet">{hit.snippet}</span>
        </NavLink>
      ))}
    </section>
  );
}

function Overview({ documents }: { documents: DocumentSummary[] }) {
  return (
    <div className="grid">
      {KINDS.map(({ kind, label, note }) => {
        const count = documents.filter((document) => document.kind === kind).length;
        return (
          <div className="card" key={kind}>
            <h2 className="card__title">{label}</h2>
            <p className="card__meta">{note}</p>
            <p style={{ marginTop: 10, color: "var(--text-2)", fontSize: 13 }}>
              {count > 0 ? `${count} 件` : "まだありません"}
            </p>
          </div>
        );
      })}
    </div>
  );
}

type Heading = { id: string; text: string; level: number };

function Reader({
  id,
  index,
  repository,
}: {
  id: string;
  index: DocumentSummary[];
  repository: string;
}) {
  const document_ = useDocument(id);
  const article = useRef<HTMLElement>(null);
  const [headings, setHeadings] = useState<Heading[]>([]);
  const { hash } = useLocation();
  const markdown = document_.data?.markdown;

  // 表示した本文から、見出しの一覧を作る。
  // biome-ignore lint/correctness/useExhaustiveDependencies: 本文が変わったら、作り直す
  useEffect(() => {
    const found = article.current?.querySelectorAll<HTMLElement>("h2[id], h3[id]") ?? [];
    setHeadings(
      Array.from(found, (element) => ({
        id: element.id,
        text: element.textContent ?? "",
        level: Number(element.tagName.slice(1)),
      })),
    );
  }, [markdown]);

  // 文書を開いたら先頭へ、見出しを指定していればその位置へ。
  // biome-ignore lint/correctness/useExhaustiveDependencies: 本文が表示されてから動かす
  useEffect(() => {
    if (!markdown) return;
    const target = hash ? window.document.getElementById(decodeURIComponent(hash.slice(1))) : null;
    if (target) target.scrollIntoView();
    else window.scrollTo({ top: 0 });
  }, [id, hash, markdown]);

  const status = useMemo(
    () => STATUS[document_.data?.status ?? ""] ?? { label: "", tone: "neutral" as const },
    [document_.data?.status],
  );

  if (document_.isPending) return <Loading label="文書を読み込んでいます" rows={2} />;
  if (document_.isError) {
    return <ErrorState error={document_.error} onRetry={() => document_.refetch()} />;
  }
  if (!document_.data) return <Empty title="文書が見つかりません" />;

  return (
    <div className="doc">
      <article ref={article} className="card prose" style={{ padding: "26px 30px" }}>
        <div className="doc__meta">
          <span className="mono">{document_.data.id}</span>
          {status.label && <Badge tone={status.tone}>{status.label}</Badge>}
          <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
            <CalendarDays size={14} aria-hidden="true" />
            <span className="visually-hidden">更新日</span>
            {document_.data.updated}
          </span>
        </div>
        <Markdown
          markdown={document_.data.markdown}
          current={document_.data}
          index={index}
          repository={repository}
        />
      </article>
      {headings.length > 1 && (
        <nav className="doc__toc" aria-label="この文書の見出し">
          <p className="doc__toc-title">この文書の見出し</p>
          {headings.map((heading) => (
            <a key={heading.id} href={`#${heading.id}`} data-level={heading.level}>
              {heading.text}
            </a>
          ))}
        </nav>
      )}
    </div>
  );
}
