// 申請のフォーム。CI が検証に使う JSON Schema から、入力欄を作る（FR-PRT-03）。
// 項目の名前（title）と説明（description）は、スキーマに書いてあるものを、そのまま出す。
// 値の検査は、API が行う。直すところは、位置（/networks/japaneast/size の形）で返ってくるので、その欄の下に出す。
import { Plus, Trash2 } from "lucide-react";
import type { ReactNode } from "react";
import type { Problem, Schema } from "../api";

type Value = unknown;
type Dict = Record<string, Value>;

type FieldProps = {
  schema: Schema;
  value: Value;
  /** 書かないことにするときは、undefined を渡す。 */
  onChange: (value: Value) => void;
  /** フォームの中の位置。直すところの位置と、同じ形。 */
  path: string;
  required: boolean;
  problems: Problem[];
};

const DATE = "^\\d{4}-\\d{2}-\\d{2}$";

export function fieldId(path: string) {
  return `field${path.replaceAll("/", "-")}`;
}

/** 位置を、項目の名前の並びにする（「ネットワーク › japaneast › VNet の大きさ」の形）。 */
export function labelOf(schema: Schema, location: string) {
  const names: string[] = [];
  let node: Schema | undefined = schema;
  for (const part of location.split("/").filter(Boolean)) {
    if (node?.properties?.[part]) {
      node = node.properties[part];
      names.push(node.title ?? part);
    } else if (node?.items && /^\d+$/.test(part)) {
      node = node.items;
      names.push(`${Number(part) + 1} つ目`);
    } else {
      break;
    }
  }
  return names.join(" › ");
}

/** スキーマの、いちばん上の項目を、順に並べる。 */
export function SchemaForm({
  schema,
  value,
  onChange,
  problems,
}: {
  schema: Schema;
  value: Dict;
  onChange: (value: Dict) => void;
  problems: Problem[];
}) {
  return (
    <Properties schema={schema} value={value} onChange={onChange} path="" problems={problems} />
  );
}

function Properties({
  schema,
  value,
  onChange,
  path,
  problems,
}: {
  schema: Schema;
  value: Dict;
  onChange: (value: Dict) => void;
  path: string;
  problems: Problem[];
}) {
  const set = (name: string, item: Value) => {
    const next = { ...value };
    if (item === undefined) delete next[name];
    else next[name] = item;
    onChange(next);
  };
  return (
    <>
      {Object.entries(schema.properties ?? {}).map(([name, node]) => (
        <Field
          key={name}
          schema={node}
          value={value[name]}
          onChange={(item) => set(name, item)}
          path={`${path}/${name}`}
          required={schema.required?.includes(name) ?? false}
          problems={problems}
        />
      ))}
    </>
  );
}

function Field(props: FieldProps) {
  const { schema } = props;
  if (schema.type === "object") return <Group {...props} />;
  if (schema.type === "boolean") return <Switch {...props} />;
  if (schema.type === "array") {
    return schema.items?.enum ? <Choices {...props} /> : <List {...props} />;
  }
  return <Single {...props} />;
}

/** 欄の名前、説明、直すところ。 */
function Labelled({
  schema,
  path,
  required,
  problems,
  children,
}: Pick<FieldProps, "schema" | "path" | "required" | "problems"> & { children: ReactNode }) {
  const id = fieldId(path);
  const found = problems.filter((problem) => problem.location === path);
  return (
    <div className="form__field" data-invalid={found.length > 0}>
      <label className="form__label" htmlFor={id}>
        {schema.title ?? path.split("/").pop()}
        <Mark required={required} />
      </label>
      {schema.description && (
        <p className="form__help" id={`${id}-help`}>
          {schema.description}
        </p>
      )}
      {children}
      <Problems id={id} found={found} />
    </div>
  );
}

function Mark({ required }: { required: boolean }) {
  return required ? (
    <span className="form__mark form__mark--required">必須</span>
  ) : (
    <span className="form__mark">任意</span>
  );
}

function Problems({ id, found }: { id: string; found: Problem[] }) {
  if (found.length === 0) return null;
  return (
    <p className="form__error" id={`${id}-error`}>
      {found.map((problem) => problem.message).join(" / ")}
    </p>
  );
}

/** 1 つの値。文字、数、選ぶもの。 */
function Single({ schema, value, onChange, path, required, problems }: FieldProps) {
  const id = fieldId(path);
  const invalid = problems.some((problem) => problem.location === path);
  const described = [schema.description && `${id}-help`, invalid && `${id}-error`]
    .filter(Boolean)
    .join(" ");
  const common = {
    id,
    "aria-invalid": invalid || undefined,
    "aria-describedby": described || undefined,
    "aria-required": required || undefined,
  };
  const text = (next: string) => onChange(next === "" ? undefined : next);

  let input: ReactNode;
  if (schema.enum) {
    input = (
      <select
        {...common}
        value={typeof value === "string" ? value : ""}
        onChange={(event) => text(event.target.value)}
      >
        <option value="">
          {schema.default === undefined ? "選んでください" : `既定（${String(schema.default)}）`}
        </option>
        {schema.enum.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    );
  } else if (schema.type === "integer") {
    input = (
      <input
        {...common}
        type="number"
        inputMode="numeric"
        min={schema.minimum}
        max={schema.maximum}
        value={typeof value === "number" ? value : ""}
        onChange={(event) =>
          onChange(event.target.value === "" ? undefined : Number(event.target.value))
        }
      />
    );
  } else if ((schema.maxLength ?? 0) > 100) {
    input = (
      <textarea
        {...common}
        rows={4}
        value={typeof value === "string" ? value : ""}
        onChange={(event) => text(event.target.value)}
      />
    );
  } else {
    input = (
      <input
        {...common}
        type={schema.pattern === DATE ? "date" : "text"}
        // 決まった形のある値（ID、名前、メールアドレス）は、勝手に直させない。
        autoCapitalize={schema.pattern ? "off" : undefined}
        autoCorrect={schema.pattern ? "off" : undefined}
        spellCheck={schema.pattern ? false : undefined}
        value={typeof value === "string" ? value : ""}
        onChange={(event) => text(event.target.value)}
      />
    );
  }
  return (
    <Labelled schema={schema} path={path} required={required} problems={problems}>
      <span className="form__input" data-kind={schema.type === "integer" ? "number" : undefined}>
        {input}
      </span>
    </Labelled>
  );
}

/** する、しない。 */
function Switch({ schema, value, onChange, path, problems }: FieldProps) {
  const id = fieldId(path);
  const found = problems.filter((problem) => problem.location === path);
  return (
    <div className="form__field" data-invalid={found.length > 0}>
      <label className="form__check">
        <input
          id={id}
          type="checkbox"
          checked={value === true}
          aria-describedby={schema.description ? `${id}-help` : undefined}
          onChange={(event) => onChange(event.target.checked ? true : undefined)}
        />
        {schema.title ?? path.split("/").pop()}
      </label>
      {schema.description && (
        <p className="form__help" id={`${id}-help`}>
          {schema.description}
        </p>
      )}
      <Problems id={id} found={found} />
    </div>
  );
}

/** いくつかの項目のまとまり。書かなくてもよいものは、「入れる」を選んでから書く。 */
function Group({ schema, value, onChange, path, required, problems }: FieldProps) {
  const id = fieldId(path);
  const found = problems.filter((problem) => problem.location === path);
  // 書くと必ず要る項目があるまとまりは、書くかどうかを、先に選ぶ。
  const optional = !required && (schema.required?.length ?? 0) > 0;
  const included = value !== undefined;
  return (
    <fieldset className="form__group" data-invalid={found.length > 0}>
      <legend className="form__legend">
        {optional ? (
          <label className="form__check">
            <input
              id={id}
              type="checkbox"
              checked={included}
              onChange={(event) => onChange(event.target.checked ? {} : undefined)}
            />
            {schema.title ?? path.split("/").pop()}
          </label>
        ) : (
          <span id={id}>{schema.title ?? path.split("/").pop()}</span>
        )}
      </legend>
      {schema.description && <p className="form__help">{schema.description}</p>}
      <Problems id={id} found={found} />
      {(!optional || included) && (
        <Properties
          schema={schema}
          value={(value as Dict | undefined) ?? {}}
          onChange={onChange}
          path={path}
          problems={problems}
        />
      )}
    </fieldset>
  );
}

/** 決まった中から、いくつか選ぶ。書かない（全体の既定に従う）と、1 つも選ばない（なし）は、別のこと。 */
function Choices({ schema, value, onChange, path, required, problems }: FieldProps) {
  const id = fieldId(path);
  const found = problems.filter((problem) => problem.location === path);
  const chosen = Array.isArray(value) ? (value as string[]) : undefined;
  // 1 つ以上が要るものは、選ばなければ、書かないのと同じ。それ以外は、書くかどうかを、先に選ぶ。
  const asks = !required && !schema.minItems;
  const toggle = (option: string, on: boolean) => {
    const next = (schema.items?.enum ?? []).filter((item) =>
      item === option ? on : chosen?.includes(item),
    );
    onChange(next.length === 0 && !asks ? undefined : next);
  };
  return (
    <fieldset className="form__group" data-invalid={found.length > 0}>
      <legend className="form__legend">
        <span>{schema.title ?? path.split("/").pop()}</span>
        <Mark required={required} />
      </legend>
      {schema.description && <p className="form__help">{schema.description}</p>}
      {schema.items?.description && <p className="form__help">{schema.items.description}</p>}
      <Problems id={id} found={found} />
      {asks && (
        <label className="form__check">
          <input
            id={id}
            type="checkbox"
            checked={chosen !== undefined}
            onChange={(event) => onChange(event.target.checked ? [] : undefined)}
          />
          この払い出しだけの内容を決める（外すと、全体の既定に従う）
        </label>
      )}
      {(!asks || chosen !== undefined) && (
        <ul className="form__choices">
          {(schema.items?.enum ?? []).map((option) => (
            <li key={option}>
              <label className="form__check">
                <input
                  type="checkbox"
                  checked={chosen?.includes(option) ?? false}
                  onChange={(event) => toggle(option, event.target.checked)}
                />
                <span className="mono">{option}</span>
              </label>
            </li>
          ))}
        </ul>
      )}
    </fieldset>
  );
}

/** 同じ形のものを、いくつか並べる。足す、外す。 */
function List({ schema, value, onChange, path, required, problems }: FieldProps) {
  const id = fieldId(path);
  const found = problems.filter((problem) => problem.location === path);
  const items = Array.isArray(value) ? (value as Value[]) : [];
  const item = schema.items ?? {};
  const title = schema.title ?? path.split("/").pop() ?? "";
  const replace = (index: number, next: Value) => {
    // 中身を消した欄も、並びには残す（外すのは、「外す」を押したとき）。
    onChange(
      items.map((current, at) =>
        at === index ? (next ?? (item.type === "object" ? {} : "")) : current,
      ),
    );
  };
  const remove = (index: number) => {
    const next = items.filter((_, at) => at !== index);
    onChange(next.length === 0 ? undefined : next);
  };
  return (
    <fieldset className="form__group" data-invalid={found.length > 0}>
      <legend className="form__legend">
        <span id={id}>{title}</span>
        <Mark required={required} />
      </legend>
      {schema.description && <p className="form__help">{schema.description}</p>}
      <Problems id={id} found={found} />
      {items.length === 0 && <p className="form__none">まだ、ありません。</p>}
      <ol className="form__items">
        {items.map((current, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: 並びの中の位置が、そのものの名前（直すところも、位置で届く）
          <li key={index} className="form__item">
            <div className="form__item-head">
              <span className="form__item-title">
                {title} {index + 1}
              </span>
              <button
                type="button"
                className="button button--ghost"
                onClick={() => remove(index)}
                aria-label={`${title} ${index + 1} を外す`}
              >
                <Trash2 size={14} aria-hidden="true" />
                外す
              </button>
            </div>
            {item.type === "object" ? (
              <Properties
                schema={item}
                value={(current as Dict | undefined) ?? {}}
                onChange={(next) => replace(index, next)}
                path={`${path}/${index}`}
                problems={problems}
              />
            ) : (
              <Single
                schema={{ ...item, title: `${title} ${index + 1}` }}
                value={current}
                onChange={(next) => replace(index, next)}
                path={`${path}/${index}`}
                required
                problems={problems}
              />
            )}
          </li>
        ))}
      </ol>
      <p>
        <button
          type="button"
          className="button button--ghost"
          onClick={() => onChange([...items, item.type === "object" ? {} : ""])}
        >
          <Plus size={14} aria-hidden="true" />
          {title}を足す
        </button>
      </p>
    </fieldset>
  );
}
