// IP アドレスの管理。基盤が持つアドレスのプールの、使いみちと空き、割り当て済みの VNet、予約した範囲。
// 数字は、ネットワークの管理（AVNM）の IPAM が返したもの。画面では計算しない（位置の絵だけ、範囲から描く）。
import { Link } from "react-router";
import { type AddressView, type Allocated, type Pool, type Session, useAddresses } from "../api";
import { Callout } from "../components/Callout";
import { Tile } from "../components/Charts";
import { Empty, ErrorState, Loading } from "../components/States";
import { addressesIn, count, dateName, percent } from "../format";

export function AddressesPage({ session }: { session: Session }) {
  const { deployed } = session.platform;
  const addresses = useAddresses(deployed);
  return (
    <>
      <header className="entry">
        <h1 className="entry__title">IP アドレス</h1>
        <div className="entry__body">
          <p>
            VNet
            のアドレスは、基盤が持つ「プール」から、重ならないように割り当てます。ここでは、プールごとの使いみちと空き、割り当て済みの
            VNet を確かめられます。数字は、Azure のネットワークの管理（IPAM）から読んでいます。
          </p>
        </div>
      </header>
      {!deployed ? (
        <Callout tone="warn" title="基盤がデプロイされていません">
          <p>アドレスの表示は、基盤がある間だけ使えます。</p>
        </Callout>
      ) : addresses.isPending ? (
        <Loading label="アドレスの使用量を読み込んでいます" />
      ) : addresses.isError ? (
        <ErrorState error={addresses.error} onRetry={() => addresses.refetch()} />
      ) : addresses.data.pools.length === 0 ? (
        <Empty title="アドレスのプールが、まだありません">
          <p>基盤のネットワークをデプロイすると、表示されます。</p>
        </Empty>
      ) : (
        <View view={addresses.data} admin={session.user.admin} />
      )}
    </>
  );
}

function View({ view, admin }: { view: AddressView; admin: boolean }) {
  const top = view.pools.filter((pool) => !pool.parent);
  return (
    <>
      <section className="entry" aria-labelledby="room-title">
        <h2 className="entry__title" id="room-title">
          払い出しに使える空き
        </h2>
        <p className="entry__note">
          新しい VNet
          は、リージョンごとの払い出し用のプールから取ります。いちばん大きい空きより大きな VNet
          は、払い出せません。
        </p>
        <div className="entry__body">
          <ul className="tiles" aria-label="リージョンごとの空き">
            {Object.entries(view.regions).map(([region, room]) => (
              <li key={region}>
                <Tile label={region} value={`${count(room.available)} 個`}>
                  {room.largest === null
                    ? "空きがありません"
                    : `いちばん大きい空きは /${room.largest}（${count(addressesIn(room.largest))} 個）`}
                </Tile>
              </li>
            ))}
          </ul>
          <p className="entry__foot">
            <Link to="/requests/new">VNet の払い出しを申請する</Link>
          </p>
        </div>
      </section>

      <section className="entry" aria-labelledby="pools-title">
        <h2 className="entry__title" id="pools-title">
          プール
        </h2>
        <p className="entry__note">
          上のプールを、下のプールに分けています。帯は、プールの範囲の中の位置です。色の付いたところが、使っている範囲です。
        </p>
        <div className="entry__body">
          <ul className="pools">
            {top.map((pool) => (
              <PoolItem key={pool.name} pool={pool} pools={view.pools} />
            ))}
          </ul>
        </div>
      </section>

      <section className="entry" aria-labelledby="allocations-title">
        <h2 className="entry__title" id="allocations-title">
          割り当て済みの VNet（{view.allocations.length} 件）
        </h2>
        <p className="entry__note">
          {admin
            ? "すべての割り当てです。"
            : "基盤の VNet（ハブ）と、あなたが見られるサブスクリプションの VNet です。"}
        </p>
        <div className="entry__body">
          {view.allocations.length === 0 ? (
            <Empty title="割り当て済みの VNet はありません" />
          ) : (
            <table className="plain stack">
              <caption className="visually-hidden">割り当て済みの VNet</caption>
              <thead>
                <tr>
                  <th scope="col">VNet</th>
                  <th scope="col">サブスクリプション</th>
                  <th scope="col">範囲</th>
                  <th scope="col">アドレスの数</th>
                  <th scope="col">プール</th>
                  <th scope="col">割り当てた日</th>
                </tr>
              </thead>
              <tbody>
                {view.allocations.map((item) => (
                  <tr key={item.id}>
                    <th scope="row">{item.name}</th>
                    <td data-label="サブスクリプション">{item.subscription}</td>
                    <td data-label="範囲">
                      <Ranges prefixes={item.prefixes} />
                    </td>
                    <td data-label="アドレスの数">{count(item.addresses)} 個</td>
                    <td data-label="プール">{describe(view.pools, item.pool)}</td>
                    <td data-label="割り当てた日">{dateName(item.since)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {view.hidden > 0 && (
            <p className="entry__note">
              ほかに、あなたが見られないサブスクリプションへの割り当てが {view.hidden} 件あります。
            </p>
          )}
        </div>
      </section>

      <section className="entry" aria-labelledby="reservations-title">
        <h2 className="entry__title" id="reservations-title">
          予約した範囲（{view.reservations.length} 件）
        </h2>
        <p className="entry__note">
          Azure の外（オンプレミスなど）で使っている範囲です。VNet の払い出しには使いません。
        </p>
        <div className="entry__body">
          {view.reservations.length === 0 ? (
            <p>予約した範囲は、ありません。</p>
          ) : (
            <Reservations items={view.reservations} pools={view.pools} />
          )}
          <p>
            範囲を予約する、予約を外すときは、
            <Link to="/requests/new/reservation">アドレスの予約と解放</Link>
            を申請します。
          </p>
        </div>
      </section>
    </>
  );
}

function Reservations({ items, pools }: { items: Allocated[]; pools: Pool[] }) {
  return (
    <table className="plain stack">
      <caption className="visually-hidden">予約した範囲</caption>
      <thead>
        <tr>
          <th scope="col">名前</th>
          <th scope="col">使いみち</th>
          <th scope="col">範囲</th>
          <th scope="col">アドレスの数</th>
          <th scope="col">プール</th>
        </tr>
      </thead>
      <tbody>
        {items.map((item) => (
          <tr key={item.id}>
            <th scope="row" className="plain__wrap">
              {item.name}
            </th>
            <td data-label="使いみち">{item.description || "—"}</td>
            <td data-label="範囲">
              <Ranges prefixes={item.prefixes} />
            </td>
            <td data-label="アドレスの数">{count(item.addresses)} 個</td>
            <td data-label="プール">{describe(pools, item.pool)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** プール 1 つ。下のプールは、中に入れ子で並べる。 */
function PoolItem({ pool, pools }: { pool: Pool; pools: Pool[] }) {
  const children = pools.filter((other) => other.parent === pool.name);
  const taken = pool.total - pool.available;
  const used = pool.total > 0 ? taken / pool.total : 0;
  const how = children.length > 0 ? "下のプールに分けています" : "使っています";
  const largest = pool.largest === null ? "" : `、いちばん大きい空きは /${pool.largest}`;
  const numbers = `${count(pool.total)} 個のうち、${count(taken)} 個（${percent(used)}）を${how}。空きは ${count(pool.available)} 個${largest}。`;
  return (
    <li className="pool">
      <div className="pool__head">
        <h3 className="pool__title">{pool.description || pool.name}</h3>
        <Ranges prefixes={pool.prefixes} />
      </div>
      <AddressMap pool={pool} used={used} />
      <p className="pool__numbers">{numbers}</p>
      {pool.free.length > 0 && (
        <details className="pool__free">
          <summary>空いている範囲（{pool.free.length} 個）</summary>
          <ul className="ranges">
            {pool.free.map((prefix) => (
              <li key={prefix}>
                <code>{prefix}</code>
                <span>{count(size(prefix))} 個</span>
              </li>
            ))}
          </ul>
        </details>
      )}
      <p className="pool__name">
        Azure での名前: <code>{pool.name}</code>
      </p>
      {children.length > 0 && (
        <ul className="pools">
          {children.map((child) => (
            <PoolItem key={child.name} pool={child} pools={pools} />
          ))}
        </ul>
      )}
    </li>
  );
}

function Ranges({ prefixes }: { prefixes: string[] }) {
  return (
    <span className="range-list">
      {prefixes.map((prefix) => (
        <code key={prefix}>{prefix}</code>
      ))}
    </span>
  );
}

/** プールの呼び名。なければ、Azure での名前。 */
function describe(pools: Pool[], name: string) {
  return pools.find((pool) => pool.name === name)?.description || name;
}

type Block = { start: number; size: number };

/** IPv4 の範囲（10.0.0.0/16 の形）を、始まりの番号と、アドレスの数にする。IPv4 でなければ null。 */
function block(prefix: string): Block | null {
  const found = /^(\d+)\.(\d+)\.(\d+)\.(\d+)\/(\d+)$/.exec(prefix);
  if (!found) return null;
  const [a, b, c, d, length] = found.slice(1).map(Number) as [
    number,
    number,
    number,
    number,
    number,
  ];
  return { start: ((a * 256 + b) * 256 + c) * 256 + d, size: addressesIn(length) };
}

function size(prefix: string) {
  return block(prefix)?.size ?? 0;
}

function address(value: number) {
  return [24, 16, 8, 0].map((shift) => Math.floor(value / 2 ** shift) % 256).join(".");
}

/** 範囲の中で、空きでないところ（使っている範囲）。続いているものは、1 つにまとめる。 */
function taken(space: Block, free: Block[]): Block[] {
  const end = space.start + space.size;
  const inside = free
    .filter((item) => item.start >= space.start && item.start + item.size <= end)
    .sort((one, other) => one.start - other.start);
  const found: Block[] = [];
  let at = space.start;
  for (const item of inside) {
    if (item.start > at) found.push({ start: at, size: item.start - at });
    at = item.start + item.size;
  }
  if (at < end) found.push({ start: at, size: end - at });
  return found;
}

/** プールの範囲の中の、使っているところの位置。色は 1 つ。数字は、下の文と表にある。 */
function AddressMap({ pool, used }: { pool: Pool; used: number }) {
  const spaces = pool.prefixes.map(block);
  const free = pool.free.map(block).filter((item): item is Block => item !== null);
  // IPv4 でない範囲は、位置を描かない（数字は、下の文にある）。
  if (spaces.some((space) => space === null)) return null;
  return (
    <span className="address-map" role="img" aria-label={`範囲の ${percent(used)} を使っています`}>
      {(spaces as Block[]).map((space) => (
        <span key={space.start} className="address-map__space" style={{ flexGrow: space.size }}>
          {taken(space, free).map((item) => (
            <i
              key={item.start}
              className="address-map__taken"
              title={`${address(item.start)} 〜 ${address(item.start + item.size - 1)}（${count(item.size)} 個）`}
              style={{
                left: `${((item.start - space.start) / space.size) * 100}%`,
                width: `${(item.size / space.size) * 100}%`,
              }}
            />
          ))}
        </span>
      ))}
    </span>
  );
}
