import { ArrowUpRight } from "lucide-react";
import { useContext, useEffect, useRef, useState } from "react";
import { Link, useLocation, useParams } from "react-router";
import {
  type DocumentSummary,
  type Session,
  useDocument,
  useDocumentSearch,
  useDocuments,
} from "../api";
import { Badge } from "../components/Badge";
import { Module, SearchText, Side } from "../components/Frame";
import { Markdown } from "../components/Markdown";
import { Empty, ErrorState, Loading } from "../components/States";
import { KINDS } from "../kinds";

const STATUS: Record<string, { label: string; tone: "ok" | "neutral" | "warn" }> = {
  approved: { label: "承認済み", tone: "ok" },
  draft: { label: "作成中", tone: "neutral" },
  superseded: { label: "廃止", tone: "warn" },
};

/** 文書の画面。一覧、探した結果、1 つの文書のどれかを、記事の欄に出す。 */
export function Docs({ session }: { session: Session }) {
  const { id } = useParams();
  const documents = useDocuments();
  const text = useContext(SearchText);

  if (id) {
    return <Reader id={id} index={documents.data ?? []} repository={session.platform.repository} />;
  }
  if (text.trim()) return <Hits text={text.trim()} />;
  if (documents.isPending) return <Loading label="文書を読み込んでいます" />;
  if (documents.isError) {
    return <ErrorState error={documents.error} onRetry={() => documents.refetch()} />;
  }
  return <Index documents={documents.data} />;
}

/** 文書の題名のリンク。番号でも探せるように、番号を前に付ける。 */
function Title({ document }: { document: DocumentSummary }) {
  return (
    <Link to={`/docs/${document.id}`}>
      <span className="docs__id">{document.id}</span> {document.title}
    </Link>
  );
}

function Index({ documents }: { documents: DocumentSummary[] }) {
  const { hash } = useLocation();

  // サイドバーのカテゴリーから来たときは、その種類のところへ移る。
  useEffect(() => {
    if (hash) window.document.getElementById(decodeURIComponent(hash.slice(1)))?.scrollIntoView();
  }, [hash]);

  return (
    <>
      <header className="entry">
        <h1 className="entry__title">文書</h1>
        <div className="entry__body">
          <p>
            基盤の決まり、使い方、設計を調べられます。リポジトリで管理している文書と同じ内容です。
          </p>
        </div>
      </header>
      {documents.length === 0 && <Empty title="文書がありません" />}
      {KINDS.map(({ kind, label, note }) => {
        const items = documents.filter((document) => document.kind === kind);
        if (items.length === 0) return null;
        return (
          <section className="entry docs__kind" key={kind} id={kind} aria-label={label}>
            <h2 className="entry__title">{label}</h2>
            <p className="entry__note">{note}</p>
            <ul className="linklist entry__body">
              {items.map((document) => (
                <li key={document.id}>
                  <Title document={document} />
                  <span className="linklist__meta">{document.updated}</span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </>
  );
}

function Hits({ text }: { text: string }) {
  const search = useDocumentSearch(text);
  const hits = search.data;
  return (
    <section className="entry" aria-labelledby="hits-title">
      <h1 className="entry__title" id="hits-title">
        見つかった文書
      </h1>
      <p className="entry__note">
        「{text}」を、題名と本文から探しました。{hits && hits.length > 0 && `${hits.length} 件。`}
      </p>
      <div className="entry__body">
        {search.isError ? (
          <ErrorState error={search.error} onRetry={() => search.refetch()} />
        ) : !hits ? (
          <Loading label="探しています" rows={2} />
        ) : hits.length === 0 ? (
          <Empty title="見つかりませんでした">
            <p>言葉を変えて試してください。</p>
          </Empty>
        ) : (
          <ul className="linklist">
            {hits.map((hit) => (
              <li key={hit.id}>
                <Title document={hit} />
                <span className="linklist__meta">{hit.updated}</span>
                <span className="linklist__snippet">{hit.snippet}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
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

  if (document_.isPending) return <Loading label="文書を読み込んでいます" rows={2} />;
  if (document_.isError) {
    return <ErrorState error={document_.error} onRetry={() => document_.refetch()} />;
  }
  const current = document_.data;
  if (!current) return <Empty title="文書が見つかりません" />;

  const status = STATUS[current.status];
  const kind = KINDS.find((item) => item.kind === current.kind);
  // 同じ種類の中での、前と次。
  const siblings = index.filter((document) => document.kind === current.kind);
  const position = siblings.findIndex((document) => document.id === current.id);
  const previous = position > 0 ? siblings[position - 1] : undefined;
  const next = position >= 0 ? siblings[position + 1] : undefined;
  const list = kind ? `/docs#${kind.kind}` : "/docs";

  const contents = headings.length > 1 && (
    <div className="toc">
      {headings.map((heading) => (
        <a key={heading.id} href={`#${heading.id}`} data-level={heading.level}>
          {heading.text}
        </a>
      ))}
    </div>
  );

  return (
    <>
      <Side>
        {contents && (
          <Module title="この文書の見出し" nav sticky>
            {contents}
          </Module>
        )}
      </Side>

      <article ref={article} className="entry">
        <p className="entry__stamp">
          <time className="entry__date" dateTime={current.updated}>
            {current.updated}
          </time>
          {status && <Badge tone={status.tone}>{status.label}</Badge>}
        </p>
        {/* サイドバーが本文の下に回る幅では、見出しの一覧を、ここでたたんで出す（docs.css）。 */}
        {contents && (
          <details className="contents">
            <summary>この文書の見出し</summary>
            <nav aria-label="この文書の見出し">{contents}</nav>
          </details>
        )}
        <div className="prose">
          <Markdown
            markdown={current.markdown}
            current={current}
            index={index}
            repository={repository}
          />
        </div>
        <footer className="entry__foot">
          {kind && (
            <span>
              カテゴリー: <Link to={list}>{kind.label}</Link>
            </span>
          )}
          <span>
            文書番号: <span className="mono">{current.id}</span>
          </span>
          <span>更新日: {current.updated}</span>
          <span>
            <a
              href={`https://github.com/${repository}/blob/main/docs/${current.path}`}
              target="_blank"
              rel="noreferrer"
            >
              GitHub で見る
              <ArrowUpRight size={13} aria-hidden="true" style={{ verticalAlign: "-2px" }} />
            </a>
          </span>
        </footer>
      </article>

      <nav className="pager" aria-label="前後の文書">
        <span>{previous && <Link to={`/docs/${previous.id}`}>« {previous.title}</Link>}</span>
        <Link to={list}>一覧</Link>
        <span className="pager__next">
          {next && <Link to={`/docs/${next.id}`}>{next.title} »</Link>}
        </span>
      </nav>
    </>
  );
}
