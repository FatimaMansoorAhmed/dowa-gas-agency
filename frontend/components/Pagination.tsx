"use client";
import { useTranslation } from "react-i18next";

/** Compact client-side pagination bar. Renders nothing at all when the list
 * fits on one page (total <= pageSize), so short lists get no footer clutter.
 * `noun` is the plural label in the range text (e.g. "transactions"). */
export default function Pagination({
  page, pageSize, total, onPage, noun,
}: { page: number; pageSize: number; total: number; onPage: (p: number) => void; noun: string }) {
  const { t } = useTranslation();
  if (total <= pageSize) return null;
  const pageCount = Math.ceil(total / pageSize);
  const safePage = Math.min(Math.max(1, page), pageCount);
  const from = (safePage - 1) * pageSize + 1;
  const to = Math.min(safePage * pageSize, total);
  const btn =
    "rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-600 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40 cursor-pointer";
  return (
    <div className="flex flex-col gap-2 border-t border-slate-200 bg-white px-4 py-3 sm:flex-row sm:items-center sm:justify-between no-print">
      <span className="text-xs text-slate-500">
        {t("pagination.showing", { defaultValue: "Showing {{from}}–{{to}} of {{total}} {{noun}}", from, to, total, noun })}
      </span>
      <div className="flex items-center gap-2">
        <button className={btn} onClick={() => onPage(safePage - 1)} disabled={safePage <= 1}>
          {t("pagination.previous", { defaultValue: "Previous" })}
        </button>
        <span className="font-mono text-[11px] text-slate-500">
          {t("pagination.pageOf", { defaultValue: "Page {{page}} of {{pages}}", page: safePage, pages: pageCount })}
        </span>
        <button className={btn} onClick={() => onPage(safePage + 1)} disabled={safePage >= pageCount}>
          {t("pagination.next", { defaultValue: "Next" })}
        </button>
      </div>
    </div>
  );
}
