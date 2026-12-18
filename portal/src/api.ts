// API との通信。画面は Azure や GitHub を直接呼ばない。すべて、ポータルの API から受け取る。
import { useQuery } from "@tanstack/react-query";

export type Session = {
  user: { name: string; email: string; admin: boolean };
  platform: {
    name: string;
    root_id: string;
    profile: string;
    deployed: boolean;
    repository: string;
    github_app: AppState;
    /** main が保護されているか。基盤管理者にだけ届く。確かめられないときは null。 */
    main_protected: boolean | null;
    /** 基盤のデプロイか削除が動いている間だけある。 */
    operation: { action: "deploy" | "destroy"; state: RunState } | null;
  };
  demo: Demo | null;
};

/** GitHub App の初期設定が、どこまで進んでいるか。 */
export type AppState = "none" | "created" | "installed" | "lost" | "unknown";

export type Setup = {
  state: AppState;
  slug: string;
  app_url: string;
  install_url: string;
  /** main が、PR と検査の合格を必須にしているか。確かめられないときは null。 */
  protected: boolean | null;
  rules_url: string;
  permissions: { name: string; access: "read" | "write"; purpose: string }[];
};

/** 基盤のパイプラインの実行と、その中のスタックの状態。 */
export type RunState = "queued" | "running" | "succeeded" | "failed" | "cancelled" | "skipped";

/** 基盤のパイプラインの実行。 */
export type Run = {
  id: number;
  action: "deploy" | "destroy" | "plan" | "change" | "daily" | "manual";
  state: RunState;
  started: string;
  url: string;
  /** ポータルから起動した人。ポータルの外から起動したものは、空。 */
  by: string;
};

/** スタックごとの進み具合。 */
export type Step = {
  name: string;
  state: RunState;
  phase: "" | "plan" | "apply" | "spec";
  url: string;
};

export type PipelineView = { runs: Run[]; shown: (Run & { steps: Step[] }) | null };

/** GitHub App を作るために、GitHub へ送るもの。 */
export type Registration = { action: string; manifest: unknown };

export type Demo = {
  personas: { key: string; label: string; name: string }[];
  persona: string;
  persona_cookie: string;
  states: { key: string; label: string }[];
  state: string;
};

export type Level = "reader" | "contributor" | "owner" | "admin";

export type Subscription = {
  id: string;
  name: string;
  display_name: string;
  kind: "platform" | "landing-zone" | "other";
  landing_zone: string;
  management_group: string;
  state: string;
  level: Level;
  can_request: boolean;
};

export type DocumentKind =
  "guide" | "requirements" | "design" | "decision" | "operations" | "other";

export type DocumentSummary = {
  id: string;
  title: string;
  kind: DocumentKind;
  status: string;
  updated: string;
  path: string;
};

export type DocumentBody = DocumentSummary & { markdown: string };
export type DocumentHit = DocumentSummary & { snippet: string };

/** 申請の状態。 */
export type RequestState =
  | "checking"
  | "check_failed"
  | "waiting"
  | "applying"
  | "done"
  | "apply_failed"
  | "rejected"
  | "withdrawn"
  | "not_sent"
  | "open"
  | "answered";

/** 申請の種類。`new` は、新しい払い出しを作る申請（対象を選ばない）。 */
export type RequestKind = { key: string; title: string; summary: string; new: boolean };

/** 申請で変わるところ。 */
export type Change = { label: string; before: string; after: string };

/** PR の検査。 */
export type Check = { name: string; state: "running" | "passed" | "failed"; url: string };

export type RequestItem = {
  id: string;
  /** 種類の名前。問い合わせは `inquiry`。 */
  kind: string;
  title: string;
  landing_zone: string;
  /** 払い出しの表示名。問い合わせでは、件名。 */
  display_name: string;
  at: string;
  who: string;
  /** 見ている人が出した申請か。 */
  mine: boolean;
  reason: string;
  state: RequestState;
  /** 差し戻しの理由。問い合わせでは、答え。 */
  note: string;
  decided_by: string;
  decided_at: string;
  /** GitHub の、PR か、失敗した実行のページ。 */
  url: string;
  changes: Change[];
  checks: Check[];
};

/** フォームに使う、JSON Schema のうち、払い出しの定義に出てくる部分。 */
export type Schema = {
  title?: string;
  description?: string;
  type?: "object" | "array" | "string" | "integer" | "boolean";
  enum?: string[];
  default?: unknown;
  properties?: Record<string, Schema>;
  required?: string[];
  items?: Schema;
  minItems?: number;
  minimum?: number;
  maximum?: number;
  maxLength?: number;
  pattern?: string;
};

export type RequestForm = { schema: Schema; value: Record<string, unknown> };

/** 申請の内容の、直すところ。`location` は、フォームの中の位置（`/networks/japaneast/size` の形）。 */
export type Problem = { location: string; message: string };

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly problems: Problem[] = [],
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { Accept: "application/json", ...init?.headers },
  });
  if (response.status === 401) {
    // サインインの期限が切れた。読み込み直すと、サインインの画面へ送られる。
    window.location.reload();
  }
  if (!response.ok) {
    let detail = "読み込めませんでした。少し待って、もう一度試してください。";
    let problems: Problem[] = [];
    try {
      const body = (await response.json()) as { detail?: unknown; problems?: Problem[] };
      if (typeof body.detail === "string") detail = body.detail;
      if (Array.isArray(body.problems)) problems = body.problems;
    } catch {
      // 本文が JSON でなければ、上の文言のままにする。
    }
    throw new ApiError(response.status, detail, problems);
  }
  return (await response.json()) as T;
}

export function get<T>(path: string): Promise<T> {
  return request<T>(path);
}

export function post<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    // このヘッダーのないリクエストを、API は受け付けない（別のサイトからの送信を防ぐ）。
    headers: { "Content-Type": "application/json", "X-Alzportal-Request": "1" },
    body: JSON.stringify(body),
  });
}

export function useSession() {
  return useQuery({
    queryKey: ["session"],
    queryFn: () => get<Session>("/api/session"),
    // 基盤のデプロイか削除が動いている間は、終わったことに気づけるように、聞き直す。
    refetchInterval: (query) => (query.state.data?.platform.operation ? 10_000 : false),
  });
}

const ACTIVE: RunState[] = ["queued", "running"];

export function isActive(state: RunState | undefined) {
  return state !== undefined && ACTIVE.includes(state);
}

/** 基盤のパイプラインの履歴と、進み具合。動いている間は、3 秒おきに聞き直す。 */
export function usePipeline() {
  return useQuery({
    queryKey: ["pipeline"],
    queryFn: () => get<PipelineView>("/api/platform/pipeline"),
    refetchInterval: (query) => (isActive(query.state.data?.shown?.state) ? 3000 : false),
  });
}

export function useSetup() {
  return useQuery({ queryKey: ["setup"], queryFn: () => get<Setup>("/api/setup") });
}

export function useSubscriptions() {
  return useQuery({
    queryKey: ["subscriptions"],
    queryFn: () => get<Subscription[]>("/api/subscriptions"),
  });
}

/** 進んでいる途中の状態。この間は、聞き直す。 */
const MOVING: RequestState[] = ["checking", "applying"];

/** 申請の一覧。自分の分。基盤管理者は、全員の分。 */
export function useRequests() {
  return useQuery({
    queryKey: ["requests"],
    queryFn: () => get<RequestItem[]>("/api/requests"),
    refetchInterval: (query) =>
      query.state.data?.some((item) => MOVING.includes(item.state)) ? 10_000 : false,
  });
}

export function useRequest(id: string | undefined) {
  return useQuery({
    queryKey: ["requests", id],
    queryFn: () => get<RequestItem>(`/api/requests/${encodeURIComponent(id ?? "")}`),
    enabled: Boolean(id),
    refetchInterval: (query) =>
      query.state.data && MOVING.includes(query.state.data.state) ? 3000 : false,
  });
}

export function useRequestKinds() {
  return useQuery({
    queryKey: ["requests", "kinds"],
    queryFn: () => get<RequestKind[]>("/api/requests/kinds"),
    staleTime: Number.POSITIVE_INFINITY,
  });
}

/** 申請のフォームと、いまの値。開くたびに、読み直す（ほかの申請で変わっているかもしれない）。 */
export function useRequestForm(kind: string | undefined, landingZone: string) {
  const query = new URLSearchParams({ kind: kind ?? "", landing_zone: landingZone });
  return useQuery({
    queryKey: ["requests", "form", kind, landingZone],
    queryFn: () => get<RequestForm>(`/api/requests/form?${query}`),
    enabled: Boolean(kind),
    staleTime: 0,
    gcTime: 0,
  });
}

/** 構成図の要素の状態。空は、状態を持たない要素（まとめるだけのもの、確かめられないもの）。 */
export type ElementState =
  "" | "ok" | "missing" | "deploying" | "destroying" | "drifted" | "failed";

/** 構成図の要素。Azure にあるもの 1 つか、それをまとめるもの。 */
export type DiagramElement = {
  id: string;
  kind: string;
  name: string;
  /** 名前の下に出す 1 行（アドレスの範囲、役割など）。 */
  detail: string;
  /** これを作るスタック。スタックが作らないものは、空。 */
  stack: string;
  /** 払い出しの名前。払い出しのスタックが作るものだけ。 */
  item: string;
  state: ElementState;
  /** なぜ、その状態か。 */
  reason: string;
  /** 状態のもとになった実行が、始まった時刻。 */
  since: string;
  /** その実行の、GitHub のページ。基盤管理者にだけ届く。 */
  url: string;
  /** 選んだときに出す情報。（見出し、値）。 */
  facts: [string, string][];
  /** 見ている人が申請できる払い出しなら、その名前。 */
  landing_zone: string;
};

/** 切り口の中での、要素の置き場所。`link` は、親とのつなぎ方（ハブとスポーク）。 */
export type DiagramNode = { id: string; parent: string; link: "" | "connected" | "pending" };

export type DiagramView = { key: string; title: string; nodes: DiagramNode[] };

export type Diagram = {
  /** パイプラインが、いま動いているか。 */
  active: boolean;
  /** 次に読み直すまでの秒数。動いている間は、短い。 */
  refresh: number;
  /** パイプラインの実行状況を、読めたか。 */
  pipeline: boolean;
  elements: DiagramElement[];
  views: DiagramView[];
};

/** 構成図。開いている間は、サーバーが決めた間隔で読み直す。画面が隠れている間は、読み直さない。 */
export function useDiagram() {
  return useQuery({
    queryKey: ["diagram"],
    queryFn: () => get<Diagram>("/api/diagram"),
    staleTime: 0,
    refetchInterval: (query) => (query.state.data?.refresh ?? 60) * 1000,
  });
}

export function useDocuments() {
  return useQuery({
    queryKey: ["docs"],
    queryFn: () => get<DocumentSummary[]>("/api/docs"),
    staleTime: Number.POSITIVE_INFINITY,
  });
}

export function useDocument(id: string | undefined) {
  return useQuery({
    queryKey: ["docs", id],
    queryFn: () => get<DocumentBody>(`/api/docs/${encodeURIComponent(id ?? "")}`),
    enabled: Boolean(id),
    staleTime: Number.POSITIVE_INFINITY,
  });
}

export function useDocumentSearch(text: string) {
  return useQuery({
    queryKey: ["docs", "search", text],
    queryFn: () => get<DocumentHit[]>(`/api/docs/search?q=${encodeURIComponent(text)}`),
    enabled: text.trim().length > 0,
    placeholderData: (previous) => previous,
  });
}
