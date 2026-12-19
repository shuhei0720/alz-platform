// セキュリティ、準拠、推奨事項のタブ。項目ごとに、影響、対策の手順、該当するリソースを出す。
// 説明と手順は、Azure が持っている文を出す（日本語の訳があれば日本語、なければ英語）。
import {
  ArrowUpRight,
  Ban,
  CircleAlert,
  Info,
  type LucideIcon,
  TriangleAlert,
  Wrench,
} from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import { Link } from "react-router";
import {
  type ComplianceGroup,
  type Exemption,
  type Severity,
  type Subscription,
  useFindings,
} from "../api";
import { Badge } from "../components/Badge";
import { Columns, Meter, Tile } from "../components/Charts";
import { Empty, ErrorState, Loading } from "../components/States";
import { dayName, resourceName } from "../format";

const POINTS = new Intl.NumberFormat("ja-JP", { maximumFractionDigits: 1 });
/** 一度に並べるリソースの数。 */
const LISTED = 20;

const LEVELS: Record<
  Severity,
  { label: string; tone: "danger" | "warn" | "neutral"; icon: LucideIcon }
> = {
  high: { label: "高", tone: "danger", icon: TriangleAlert },
  medium: { label: "中", tone: "warn", icon: CircleAlert },
  low: { label: "低", tone: "neutral", icon: Info },
};

/** 重大度や影響の札。`what` は、何の度合いか（「重大度」「影響」）。 */
export function LevelBadge({ what, level }: { what: string; level: Severity }) {
  const { label, tone, icon } = LEVELS[level] ?? LEVELS.low;
  return (
    <Badge tone={tone} icon={icon}>
      {what} {label}
    </Badge>
  );
}

/** セキュアスコアの推移。定期通知が、実行のたびに残した点数（Azure は、過去の点数を返さない）。 */
function ScoreTrend({ history }: { history: { date: string; score: number }[] }) {
  const [table, setTable] = useState(false);
  const first = history[0];
  const last = history[history.length - 1];
  if (!first || !last) return null;
  const title = "セキュアスコアの推移（%）";
  const moved =
    last.score === first.score
      ? "変わっていません"
      : `${Math.abs(last.score - first.score)} ポイント${last.score > first.score ? "上がりました" : "下がりました"}`;
  return (
    <figure className="figure">
      <figcaption className="figure__head">
        <span className="figure__title">{title}</span>
        <button
          type="button"
          className="button button--ghost"
          aria-pressed={table}
          onClick={() => setTable(!table)}
        >
          表で見る
        </button>
      </figcaption>
      {table ? (
        <table className="plain figure__table">
          <thead>
            <tr>
              <th scope="col">確かめた日</th>
              <th scope="col">スコア</th>
            </tr>
          </thead>
          <tbody>
            {history.map((point) => (
              <tr key={point.date}>
                <th scope="row">{dayName(point.date)}</th>
                <td>{point.score}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <Columns
          title={title}
          columns={history.map((point) => ({
            key: point.date,
            label: dayName(point.date),
            value: point.score,
          }))}
          format={(value) => `${value}%`}
          axis={(column, index) =>
            index === 0 || index === history.length - 1 ? column.label : ""
          }
        />
      )}
      <p className="figure__note">
        {dayName(first.date)}の {first.score}% から、{dayName(last.date)}の {last.score}% へ、
        {moved}。定期通知を実行した日の点数です。
      </p>
    </figure>
  );
}

/** 開いて読む項目。見出しの行に、札、題、補足を並べる。 */
export function Finding({
  badge,
  title,
  meta,
  children,
}: {
  badge: ReactNode;
  title: string;
  meta: string;
  children: ReactNode;
}) {
  return (
    <li>
      <details className="finding">
        <summary>
          {badge}
          <span className="finding__title">{title}</span>
          <span className="finding__meta">{meta}</span>
        </summary>
        <div className="finding__body">{children}</div>
      </details>
    </li>
  );
}

/** Azure の文。「・」で始まる行は、箇条書きにまとめる。 */
export function Lines({ lines }: { lines: string[] }) {
  const blocks: { list: boolean; lines: string[] }[] = [];
  for (const line of lines) {
    const list = line.startsWith("・");
    const last = blocks[blocks.length - 1];
    if (last && last.list === list && list) last.lines.push(line);
    else blocks.push({ list, lines: [line] });
  }
  return (
    <>
      {blocks.map((block, index) =>
        block.list ? (
          // biome-ignore lint/suspicious/noArrayIndexKey: 並びの変わらない文なので、位置を鍵にしてよい
          <ol key={index} className="finding__steps">
            {block.lines.map((line) => (
              <li key={line}>{line.slice(1)}</li>
            ))}
          </ol>
        ) : (
          // biome-ignore lint/suspicious/noArrayIndexKey: 並びの変わらない文なので、位置を鍵にしてよい
          <p key={index}>{block.lines[0]}</p>
        ),
      )}
    </>
  );
}

/** 該当するリソース。名前は、Azure ポータルの、そのリソースの画面へのリンク。 */
function Resources({ ids, total = ids.length }: { ids: string[]; total?: number }) {
  if (ids.length === 0) return <p>サブスクリプションの全体が対象です。</p>;
  return (
    <>
      <ul className="resources">
        {ids.slice(0, LISTED).map((id) => {
          const { name, where } = resourceName(id);
          return (
            <li key={id}>
              <a
                href={`https://portal.azure.com/#@/resource${id}`}
                target="_blank"
                rel="noreferrer"
                title={id}
              >
                {name}
              </a>
              {where && <span className="resources__where">{where}</span>}
            </li>
          );
        })}
      </ul>
      {total > LISTED && <p className="finding__more">ほか {total - LISTED} 件</p>}
    </>
  );
}

export function Security({
  subscription,
  requestable,
}: {
  subscription: Subscription;
  /** 見ている人が、このサブスクリプションについて申請できるか。 */
  requestable: boolean;
}) {
  const found = useFindings(subscription.id, "security");
  if (found.isPending) return <Loading label="セキュリティの状態を読み込んでいます" />;
  if (found.isError) return <ErrorState error={found.error} onRetry={() => found.refetch()} />;
  const { score, controls, recommendations, history } = found.data;
  return (
    <>
      <section className="entry" aria-labelledby="score-title">
        <h2 className="entry__title" id="score-title">
          セキュアスコア
        </h2>
        <p className="entry__note">
          Defender for Cloud が、Microsoft Cloud Security Benchmark に照らして採点した点数です。
        </p>
        <div className="entry__body">
          {score && score.percentage !== null ? (
            <ul className="tiles">
              <li>
                <Tile label="スコア" value={`${score.percentage}%`}>
                  <Meter
                    value={score.percentage / 100}
                    label={`100 点満点の ${score.percentage} 点`}
                  />
                  {POINTS.format(score.current)} ／ {POINTS.format(score.max)} 点
                </Tile>
              </li>
            </ul>
          ) : (
            <p>
              まだ採点されていません。リソースを作ってから、最初の採点まで、1 日ほどかかります。
            </p>
          )}
          {history.length > 1 && <ScoreTrend history={history} />}
          {controls.length > 0 && (
            <table className="plain stack">
              <caption className="visually-hidden">コントロールごとの得点</caption>
              <thead>
                <tr>
                  <th scope="col">コントロール（点数のまとまり）</th>
                  <th scope="col">得点</th>
                  <th scope="col">満たしていないリソース</th>
                </tr>
              </thead>
              <tbody>
                {controls.map((control) => (
                  <tr key={control.name}>
                    <th scope="row" className="plain__wrap">
                      {control.name}
                    </th>
                    <td data-label="得点">
                      {POINTS.format(control.current)} ／ {POINTS.format(control.max)}
                    </td>
                    <td data-label="満たしていないリソース">{control.unhealthy} 件</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </section>

      <section className="entry" aria-labelledby="recommendations-title">
        <h2 className="entry__title" id="recommendations-title">
          満たしていない推奨事項（{recommendations.length} 件）
        </h2>
        <p className="entry__note">
          重大度の高い順です。開くと、説明、対策の手順、該当するリソースが出ます。
        </p>
        <div className="entry__body">
          {recommendations.length === 0 ? (
            <Empty title="満たしていない推奨事項はありません" />
          ) : (
            <ul className="findings">
              {recommendations.map((item) => (
                <Finding
                  key={item.key}
                  badge={<LevelBadge what="重大度" level={item.severity} />}
                  title={item.title}
                  meta={`リソース ${item.resources.length} 件`}
                >
                  <Lines lines={item.description} />
                  {item.control && (
                    <p>
                      コントロール「{item.control}」に数えられます。
                      {item.gain > 0 &&
                        `このコントロールをすべて満たすと、+${POINTS.format(item.gain)} 点。`}
                    </p>
                  )}
                  <h3>対策の手順</h3>
                  <Lines lines={item.remediation} />
                  <h3>該当するリソース</h3>
                  <Resources ids={item.resources} />
                  {requestable && (
                    <p>
                      {item.mcsb ? (
                        <Link
                          to={`/requests/new/exemption?landing_zone=${subscription.landing_zone}&mcsb=${item.mcsb}`}
                        >
                          この推奨事項の適用除外を申請する
                        </Link>
                      ) : (
                        "ポリシーから出たものではないので、ポータルの申請では除外できません。"
                      )}
                    </p>
                  )}
                  {item.link && (
                    <p>
                      <a href={item.link} target="_blank" rel="noreferrer">
                        Azure ポータルで、この推奨事項を開く
                        <ArrowUpRight size={13} aria-hidden="true" />
                      </a>
                    </p>
                  )}
                </Finding>
              ))}
            </ul>
          )}
          {requestable && (
            <p className="entry__note">
              承知のうえで受け入れる推奨事項は、開いた中から、適用除外を申請できます。Microsoft
              Cloud Security Benchmark の v1 と v2 の両方にあるものは、まとめて除外します。
            </p>
          )}
        </div>
      </section>
    </>
  );
}

const EFFECTS: Record<
  string,
  { label: string; tone: "danger" | "warn" | "info"; icon: LucideIcon }
> = {
  deny: { label: "拒否", tone: "danger", icon: Ban },
  denyaction: { label: "拒否", tone: "danger", icon: Ban },
  audit: { label: "記録", tone: "warn", icon: CircleAlert },
  auditifnotexists: { label: "記録", tone: "warn", icon: CircleAlert },
  modify: { label: "自動で直す", tone: "info", icon: Wrench },
  deployifnotexists: { label: "自動で直す", tone: "info", icon: Wrench },
};

function EffectBadge({ effect }: { effect: string }) {
  const found = EFFECTS[effect];
  if (!found) return <Badge>{effect || "不明"}</Badge>;
  return (
    <Badge tone={found.tone} icon={found.icon}>
      {found.label}
    </Badge>
  );
}

export function Compliance({
  subscription,
  requestable,
}: {
  subscription: Subscription;
  /** 見ている人が、このサブスクリプションについて申請できるか。 */
  requestable: boolean;
}) {
  const found = useFindings(subscription.id, "compliance");
  if (found.isPending) return <Loading label="準拠の状態を読み込んでいます" />;
  if (found.isError) return <ErrorState error={found.error} onRetry={() => found.refetch()} />;
  const { groups, exemptions } = found.data;
  const total = groups.reduce((sum, group) => sum + group.items.length, 0);
  return (
    <>
      <section className="entry" aria-labelledby="noncompliant-title">
        <h2 className="entry__title" id="noncompliant-title">
          ポリシーの非準拠（{total} 件）
        </h2>
        <p className="entry__note">
          割り当てごとにまとめています。「拒否」は、同じものを新しく作ろうとすると止められるもの。「記録」は、止めずに記録だけするもの。Microsoft
          Cloud Security Benchmark
          のものは、ここには出さず、セキュリティのタブの推奨事項に出します。
        </p>
        <div className="entry__body">
          {groups.length === 0 ? (
            <Empty title="非準拠はありません" />
          ) : (
            groups.map((group) => (
              <Assignment
                key={group.name}
                group={group}
                landingZone={requestable ? subscription.landing_zone : ""}
              />
            ))
          )}
        </div>
      </section>

      <section className="entry" aria-labelledby="exemptions-title">
        <h2 className="entry__title" id="exemptions-title">
          効いている適用除外（{exemptions.length} 件）
        </h2>
        <p className="entry__note">
          期限を付けたものは、期限を過ぎると消え、ポリシーがまた掛かります。期限のないものは、外す申請をするまで効きます。
        </p>
        <div className="entry__body">
          {exemptions.length === 0 ? <p>ありません。</p> : <Exemptions exemptions={exemptions} />}
        </div>
      </section>
    </>
  );
}

/** 割り当て 1 つと、その中の非準拠。 */
function Assignment({ group, landingZone }: { group: ComplianceGroup; landingZone: string }) {
  const id = useId();
  return (
    <section className="policy" aria-labelledby={id}>
      <h3 className="policy__title" id={id}>
        {group.title}
      </h3>
      {group.description && group.description !== group.title && (
        <p className="policy__about">{group.description}</p>
      )}
      <ul className="findings">
        {group.items.map((item) => (
          <Finding
            key={`${item.reference}|${item.title}`}
            badge={<EffectBadge effect={item.effect} />}
            title={item.title}
            meta={`リソース ${item.total} 件`}
          >
            {item.description && <p>{item.description}</p>}
            {item.message && (
              <>
                <h4>違反したときに出るメッセージ</h4>
                <p className="quote">{item.message}</p>
              </>
            )}
            <h4>該当するリソース</h4>
            <Resources
              ids={item.resources.filter((resource) => resourceName(resource).where !== "")}
              total={item.total}
            />
            {group.exemptable && item.reference && (
              <p>
                適用除外の申請で、このポリシーだけを除外するときに書く名前:{" "}
                <code>{item.reference}</code>
              </p>
            )}
          </Finding>
        ))}
      </ul>
      <p className="policy__exempt">
        {group.exemptable ? (
          <>
            適用除外の申請に書く、割り当ての名前: <code>{group.exemptable}</code>
            {landingZone && (
              <>
                {" "}
                <Link to={`/requests/new/exemption?landing_zone=${landingZone}`}>
                  適用除外を申請する
                </Link>
              </>
            )}
          </>
        ) : (
          "基盤が割り当てたものではないので、ポータルの申請では除外できません。"
        )}
      </p>
    </section>
  );
}

const CATEGORIES = { waiver: "承知のうえで受け入れる", mitigated: "別の方法で満たしている" };

function Exemptions({ exemptions }: { exemptions: Exemption[] }) {
  return (
    <table className="plain stack">
      <thead>
        <tr>
          <th scope="col">名前</th>
          <th scope="col">対象</th>
          <th scope="col">理由</th>
          <th scope="col">期限</th>
        </tr>
      </thead>
      <tbody>
        {exemptions.map((item) => (
          <tr key={item.name}>
            <th scope="row" className="mono">
              {item.name}
            </th>
            <td data-label="対象">
              {item.mcsb ? (
                <>
                  Microsoft Cloud Security Benchmark（v1・v2）:{" "}
                  {(item.titles ?? item.mcsb).join("、")}
                </>
              ) : (
                <code>{item.assignment}</code>
              )}
              {item.policies && <>（{item.policies.join("、")}）</>}
              {item.resource_group && (
                <>
                  <br />
                  範囲: {[item.resource_group, item.resource].filter(Boolean).join(" / ")}
                </>
              )}
            </td>
            <td data-label="理由">
              {CATEGORIES[item.category]}。{item.reason}
            </td>
            <td data-label="期限">{item.expires ?? "なし"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function Advisor({ subscription }: { subscription: Subscription }) {
  const found = useFindings(subscription.id, "advisor");
  if (found.isPending) return <Loading label="推奨事項を読み込んでいます" />;
  if (found.isError) return <ErrorState error={found.error} onRetry={() => found.refetch()} />;
  const { recommendations } = found.data;
  return (
    <section className="entry" aria-labelledby="advisor-title">
      <h2 className="entry__title" id="advisor-title">
        Azure Advisor の推奨事項（{recommendations.length} 件）
      </h2>
      <p className="entry__note">
        費用、信頼性、性能、運用についての提案です。影響の大きい順。セキュリティの分は、セキュリティのタブに出ます。文は、Azure
        のもの（英語）のままです。
      </p>
      <div className="entry__body">
        {recommendations.length === 0 ? (
          <Empty title="推奨事項はありません" />
        ) : (
          <ul className="findings">
            {recommendations.map((item) => (
              <Finding
                key={`${item.category}|${item.problem}`}
                badge={<LevelBadge what="影響" level={item.impact} />}
                title={item.problem}
                meta={`${item.category} ・ ${
                  item.resources.length > 0 ? `リソース ${item.resources.length} 件` : "全体"
                }`}
              >
                <h3>対策</h3>
                <p>{item.solution}</p>
                <h3>該当するリソース</h3>
                <Resources ids={item.resources} />
                {item.learn && (
                  <p>
                    <a href={item.learn} target="_blank" rel="noreferrer">
                      くわしい説明（Microsoft Learn）
                      <ArrowUpRight size={13} aria-hidden="true" />
                    </a>
                  </p>
                )}
              </Finding>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
