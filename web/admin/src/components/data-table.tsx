import type { ReactNode } from "react";

export type Column<T> = {
  key: string;
  title: string;
  cell: (row: T) => ReactNode;
  /** Shown beside the main text on a phone instead of in a column of its own. */
  secondary?: boolean;
};

type TableProps<T> = {
  rows: T[];
  columns: Column<T>[];
  rowKey: (row: T) => string;
  caption: string;
  /** What each row may do, such as a button; shown last. */
  actions?: ((row: T) => ReactNode) | undefined;
};

/** A table on a computer; on a phone each row becomes a card in a list, so nothing scrolls sideways. */
export function DataTable<T>({ rows, columns, rowKey, caption, actions }: TableProps<T>) {
  return (
    <>
      <div className="hidden overflow-hidden rounded-lg border sm:block">
        <table className="w-full text-sm">
          <caption className="sr-only">{caption}</caption>
          <thead className="bg-muted text-muted-foreground">
            <tr>
              {columns.map((c) => (
                <th key={c.key} scope="col" className="px-4 py-2 text-start font-medium">
                  {c.title}
                </th>
              ))}
              {actions && (
                <th scope="col" className="px-4 py-2">
                  <span className="sr-only">{caption}</span>
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={rowKey(row)} className="border-t">
                {columns.map((c) => (
                  <td key={c.key} className="px-4 py-3 align-middle">
                    {c.cell(row)}
                  </td>
                ))}
                {actions && <td className="px-4 py-3 text-end">{actions(row)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ul className="grid gap-2 sm:hidden" aria-label={caption}>
        {rows.map((row) => (
          <li key={rowKey(row)} className="grid gap-2 rounded-lg border p-4 text-sm">
            <dl className="grid gap-1">
              {columns.map((c) => (
                <div key={c.key} className="flex justify-between gap-4">
                  <dt className="text-muted-foreground">{c.title}</dt>
                  <dd className="text-end">{c.cell(row)}</dd>
                </div>
              ))}
            </dl>
            {actions && <div>{actions(row)}</div>}
          </li>
        ))}
      </ul>
    </>
  );
}
