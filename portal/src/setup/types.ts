// 初期設定アプリの API（src/alzsetup/web.py）が返す形。

export type StepState = "waiting" | "running" | "done" | "failed";

export type StepName =
  "access" | "seed" | "key" | "restore" | "commit" | "pipelines" | "portal" | "remove";

export type RunView = {
  state: StepState;
  steps: {
    name: StepName;
    state: StepState;
    count: number;
    latest: string;
    /** サインインした人に、開いてもらう URL（`main` が保護されているときの PR）。 */
    ask: string;
    error: string;
  }[];
  workflows: { name: string; url: string; done: boolean; ok: boolean }[];
  portal_url: string;
  /** 作業の間の権限を外せず、残っている。 */
  held: boolean;
};

export type SetupState = {
  person: { name: string; account: string } | null;
  finished: boolean;
  demo: boolean;
  /** ひな形のリポジトリ（`<所有者>/<名前>`）。サインインの後だけある。 */
  template?: string;
  app?: { slug: string; owner: string; owner_type: string; install_url: string } | null;
  repository?: { name: string; url: string; own: boolean } | null;
  run?: RunView | null;
  /** 全部消す作業。始めた後だけある。 */
  removal?: { root_id: string; run: RunView } | null;
};

/** このテナントにすでにある常設部分。 */
export type Installed = {
  id: string;
  root_id: string;
  subscription: string;
  /** 基盤のリソースグループで、まだ残っているもの。 */
  remaining: string[];
};

export type Repository = { id: number; name: string };

export type Role = "control_plane" | "management" | "connectivity" | "security";

export type Answers = {
  root_id: string;
  root_display_name: string;
  subscriptions: Record<Role, string>;
  regions: { name: string; address_space: string }[];
  contacts: string[];
  budgets: Record<Role, number>;
  user_domain: string;
  billing_scope: string;
};

export type Options = {
  subscriptions: { id: string; name: string }[];
  regions: { name: string; display_name: string; paired: string; primary: boolean }[];
  billing_scopes: { id: string; name: string }[];
  domains: string[];
  answers: Answers;
};

/** 直すところ。`field` は入力欄の名前（分からなければ空）。 */
export type Fault = { field: string; message: string };
