// 文書（Markdown）の表示。表、図（Mermaid）、文書どうしのリンクを扱う。
import { Maximize2, X } from "lucide-react";
import {
  type ComponentProps,
  type CSSProperties,
  isValidElement,
  type ReactNode,
  useEffect,
  useRef,
  useState,
} from "react";
import ReactMarkdown from "react-markdown";
import { Link } from "react-router";
import rehypeSlug from "rehype-slug";
import remarkGfm from "remark-gfm";
import type { DocumentSummary } from "../api";

type Target = { to: string } | { href: string; external: boolean };

/**
 * 文書の中のリンクの行き先を決める。
 * ほかの文書へのリンクは、ポータルの中の文書の画面へ。文書でないファイルへのリンクは、GitHub へ。
 */
export function resolveLink(
  href: string,
  current: DocumentSummary,
  index: DocumentSummary[],
  repository: string,
): Target {
  if (href.startsWith("#")) return { href, external: false };
  if (/^[a-z][a-z0-9+.-]*:/i.test(href)) return { href, external: true };

  const url = new URL(href, `https://repository.invalid/docs/${current.path}`);
  const path = decodeURIComponent(url.pathname.slice(1));
  const found = index.find((document) => `docs/${document.path}` === path);
  if (found) return { to: `/docs/${found.id}${url.hash}` };
  return { href: `https://github.com/${repository}/blob/main/${path}${url.hash}`, external: true };
}

export function Markdown({
  markdown,
  current,
  index,
  repository,
}: {
  markdown: string;
  current: DocumentSummary;
  index: DocumentSummary[];
  repository: string;
}) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      rehypePlugins={[rehypeSlug]}
      components={{
        a({ href = "", children }) {
          const target = resolveLink(href, current, index, repository);
          if ("to" in target) return <Link to={target.to}>{children}</Link>;
          return target.external ? (
            <a href={target.href} target="_blank" rel="noreferrer">
              {children}
            </a>
          ) : (
            <a href={target.href}>{children}</a>
          );
        },
        table({ children }) {
          return <Table>{children}</Table>;
        },
        pre({ children, ...rest }) {
          const chart = mermaidSource(children);
          return chart === null ? <pre {...rest}>{children}</pre> : <Diagram chart={chart} />;
        },
      }}
    >
      {markdown}
    </ReactMarkdown>
  );
}

/**
 * 表。幅の狭い画面では、行を 1 枚の札にして、欄の見出しを値の前に出す（components.css の stack）。
 * そのために、表示したあとで、それぞれの欄に、列の見出しを書いておく。
 */
export function Table({ children }: { children: ReactNode }) {
  const table = useRef<HTMLTableElement>(null);
  useEffect(() => {
    const heads = Array.from(
      table.current?.querySelectorAll("thead th") ?? [],
      (head) => head.textContent ?? "",
    );
    for (const row of table.current?.querySelectorAll("tbody tr") ?? []) {
      Array.from(row.children).forEach((cell, column) => {
        cell.setAttribute("data-label", heads[column] ?? "");
      });
    }
  });
  return (
    <div className="table-wrap">
      <table ref={table} className="stack">
        {children}
      </table>
    </div>
  );
}

/** コードブロックが Mermaid の図なら、その中身を返す。 */
function mermaidSource(children: ReactNode): string | null {
  if (!isValidElement<ComponentProps<"code">>(children)) return null;
  const { className = "", children: text } = children.props;
  return className.includes("language-mermaid") && typeof text === "string" ? text : null;
}

let diagrams = 0;

/** 図を描く。図の部品は大きいので、図のある文書を開いたときに読み込む。 */
function Diagram({ chart }: { chart: string }) {
  const [svg, setSvg] = useState<string | null>(null);
  const [width, setWidth] = useState("720px");
  const [failed, setFailed] = useState(false);
  const [large, setLarge] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    let current = true;
    const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    import("mermaid")
      .then(async ({ default: mermaid }) => {
        // 図の色を、画面の色（tokens.css）に合わせる。
        const tokens = getComputedStyle(document.documentElement);
        const color = (name: string) => tokens.getPropertyValue(name).trim();
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          theme: "base",
          themeVariables: {
            darkMode: dark,
            background: color("--paper"),
            primaryColor: color("--paper-2"),
            primaryTextColor: color("--ink"),
            primaryBorderColor: color("--rule-strong"),
            secondaryColor: color("--paper-2"),
            tertiaryColor: color("--paper"),
            lineColor: color("--ink-2"),
            clusterBkg: color("--paper"),
            clusterBorder: color("--rule-strong"),
            edgeLabelBackground: color("--paper"),
          },
          // 文字の幅を測るのに使うので、「inherit」ではなく、実際の書体の名前を渡す。
          fontFamily: getComputedStyle(document.body).fontFamily,
        });
        diagrams += 1;
        const result = await mermaid.render(`diagram-${diagrams}`, chart);
        if (!current) return;
        setSvg(result.svg);
        // Mermaid は、図の元の幅を、SVG の max-width に書く。
        setWidth(/max-width:\s*([\d.]+px)/.exec(result.svg)?.[1] ?? "720px");
      })
      .catch(() => current && setFailed(true));
    return () => {
      current = false;
    };
  }, [chart]);

  useEffect(() => {
    if (large) dialog.current?.showModal();
  }, [large]);

  if (failed) {
    return (
      <pre>
        <code>{chart}</code>
      </pre>
    );
  }
  if (svg === null) return <div className="diagram skeleton" style={{ height: 180 }} />;
  // Mermaid が、securityLevel: strict で無害にした SVG を返す。
  const picture = { __html: svg };
  return (
    <div className="diagram">
      {/* biome-ignore lint/security/noDangerouslySetInnerHtml: 上の説明のとおり */}
      <div role="img" aria-label="図" dangerouslySetInnerHTML={picture} />
      <button
        type="button"
        className="button button--ghost diagram__zoom"
        aria-label="図を大きく表示"
        title="大きく表示"
        onClick={() => setLarge(true)}
      >
        <Maximize2 size={16} aria-hidden="true" />
        <span className="diagram__zoom-text">大きく表示</span>
      </button>
      {large && (
        <dialog
          ref={dialog}
          className="diagram__dialog"
          aria-label="図"
          // 図の元の幅。大きく表示したときは、この幅で見せる（docs.css）。
          style={{ "--natural": width } as CSSProperties}
          onClose={() => setLarge(false)}
        >
          <form method="dialog">
            <button
              type="submit"
              className="button button--ghost button--icon"
              aria-label="閉じる"
              title="閉じる"
            >
              <X size={18} aria-hidden="true" />
            </button>
          </form>
          {/* biome-ignore lint/security/noDangerouslySetInnerHtml: 上の説明のとおり */}
          <div className="diagram__large" dangerouslySetInnerHTML={picture} />
        </dialog>
      )}
    </div>
  );
}
