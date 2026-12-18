import { Eye, type LucideIcon, Pencil, ShieldCheck, UserCog } from "lucide-react";
import type { ReactNode } from "react";
import type { Level } from "../api";

type Tone = "neutral" | "ok" | "warn" | "danger" | "info";

export function Badge({
  tone = "neutral",
  icon: Icon,
  children,
}: {
  tone?: Tone;
  icon?: LucideIcon;
  children: ReactNode;
}) {
  return (
    <span className={tone === "neutral" ? "badge" : `badge badge--${tone}`}>
      {Icon && <Icon size={13} aria-hidden="true" />}
      {children}
    </span>
  );
}

const LEVELS: Record<Level, { label: string; tone: Tone; icon: LucideIcon }> = {
  owner: { label: "所有者", tone: "ok", icon: ShieldCheck },
  contributor: { label: "共同作成者", tone: "info", icon: Pencil },
  reader: { label: "閲覧者", tone: "neutral", icon: Eye },
  admin: { label: "基盤管理者として表示", tone: "warn", icon: UserCog },
};

/** そのサブスクリプションでの、見ている人の権限。 */
export function LevelBadge({ level }: { level: Level }) {
  const { label, tone, icon } = LEVELS[level];
  return (
    <Badge tone={tone} icon={icon}>
      {label}
    </Badge>
  );
}
