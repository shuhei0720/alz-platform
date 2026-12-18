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
  permissions: { name: string; access: "read" | "write"; purpose: string }[];
};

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

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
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
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // 本文が JSON でなければ、上の文言のままにする。
    }
    throw new ApiError(response.status, detail);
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
  return useQuery({ queryKey: ["session"], queryFn: () => get<Session>("/api/session") });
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
