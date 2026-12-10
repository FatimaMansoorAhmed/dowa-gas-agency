"use client";
import { useState } from "react";
import { Layers } from "lucide-react";
import { useTranslation } from "react-i18next";
import { parseServerDate } from "@/lib/format";
import type { ShopStockBatch } from "@/lib/types";

function dateOnly(iso: string) {
  const d = parseServerDate(iso);
  if (isNaN(d.getTime())) return "—";
  return new Intl.DateTimeFormat("en-US", { timeZone: "Asia/Karachi", month: "short", day: "numeric" }).format(d);
}

/** Stock Batches (FIFO Breakdown & Inventory Flow) — read-only view of
 * ShopStockBatch rows exactly as the backend's FIFO consumption engine
 * sees them (routers/shops.py's _apply_shop_sale/_reverse_shop_sale
 * remain the sole authority on quantity_remaining; this component only
 * ever displays it). `batches` is always the LIVE/unfiltered list — the
 * "carrying balances" (summary bar) must never shift just because the
 * table below is narrowed to a past month, per spec. `tableBatches` is
 * what actually renders as rows, which the parent may have filtered by
 * month independently.
 *
 * Carried Over / Today's Loaded come in as props (detail.stock's own
 * total_opening_stock/total_new_load — routers/shops.py's
 * _compute_stock_summary), NOT recomputed here by filtering `batches` on
 * quantity_remaining: quantity_remaining is LIVE and already reflects
 * today's sales by the time this renders, so summing it for "before
 * today" batches would silently show today's post-sale leftovers as the
 * opening balance, not what was actually carried over — the exact
 * quantity_remaining-as-history trap the FIFO audit flagged. Net
 * Remaining is the one figure legitimately read live from `batches`
 * (quantity_remaining IS the current FIFO pointer, which is exactly what
 * "what's left right now" means). */
export default function ShopStockBatchesPanel({
  batches, tableBatches, totalOpeningStock, totalNewLoad, totalSoldToday,
  monthFilter, onMonthFilterChange, monthOptions, alwaysExpanded = false,
}: {
  alwaysExpanded?: boolean; // true when a parent card already controls open/closed
  batches: ShopStockBatch[];
  tableBatches: ShopStockBatch[];
  totalOpeningStock: string; // detail.stock.total_opening_stock — carried over, derived from history
  totalNewLoad: string;      // detail.stock.total_new_load — today's loaded, derived from history
  totalSoldToday: string;
  monthFilter: string; // "" = live/all
  onMonthFilterChange: (month: string) => void;
  monthOptions: string[]; // e.g. ["2026-08", "2026-07", ...], newest first
}) {
  const { t } = useTranslation();
  // Collapsed by default (§ Shop Detail visual redesign) — a detail view,
  // not something that needs to be visible on every page load. Still
  // renders in full for print, matching the Correction History pattern
  // this mirrors (hidden print:block on the collapsed content).
  const [expandedState, setExpanded] = useState(false);
  const expanded = alwaysExpanded || expandedState;
  const PAGE_SIZE = 15;
  const [page, setPage] = useState(0);
  const pageCount = Math.max(1, Math.ceil(tableBatches.length / PAGE_SIZE));
  const safePage = Math.min(page, pageCount - 1);
  const pagedBatches = tableBatches.slice(safePage * PAGE_SIZE, (safePage + 1) * PAGE_SIZE);
  const carriedOver = parseFloat(totalOpeningStock) || 0;
  const todaysLoaded = parseFloat(totalNewLoad) || 0;
  const totalAvailable = carriedOver + todaysLoaded;
  const soldToday = parseFloat(totalSoldToday) || 0;
  // Ground truth, not a subtraction — the direct live sum across every
  // active batch, so this can never drift from what the table itself shows.
  const netRemaining = batches.reduce((sum, b) => sum + parseFloat(b.quantity_remaining), 0);

  const fmt = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(4).replace(/0+$/, "").replace(/\.$/, ""));

  return (
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
      <button
        onClick={() => { if (!alwaysExpanded) setExpanded((v) => !v); }}
        className="flex w-full items-center justify-between gap-4 border-b border-slate-100 bg-slate-50/60 px-6 py-5 text-left transition hover:bg-slate-100/60 cursor-pointer no-print"
      >
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-slate-100 text-slate-600">
            <Layers size={20} />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="font-display text-xl font-bold text-slate-900">{t("shopDetail.stockBatches")}</h2>
              <span className="rounded-full bg-slate-100 px-2.5 py-1 font-mono text-[10px] font-semibold text-slate-500">
                {batches.length}
              </span>
            </div>
            <p className="mt-1 text-sm text-slate-500">{t("shopDetail.stockBatchesCaption")}</p>
          </div>
        </div>

        {!alwaysExpanded && (
          <span className="shrink-0 text-xs font-semibold text-teal">
            {expanded ? t("shopDetail.hideDetails") : t("shopDetail.showDetails")}
          </span>
        )}
      </button>

      {/* Printed in full regardless of expanded state (hidden print:block),
          same convention as Correction History further down the page. */}
      <div className={expanded ? "" : "hidden print:block"}>

        <div className="flex flex-col gap-4 border-b border-slate-200 bg-white px-6 py-5 lg:flex-row lg:items-center lg:justify-end">
          <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
            <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">{t("shopDetail.inspectMonth")}</span>
            <select
              value={monthFilter}
              onChange={(e) => onMonthFilterChange(e.target.value)}
              className="border-0 bg-transparent font-mono text-xs font-semibold text-slate-700 outline-none"
            >
              <option value="">{t("shopDetail.liveAllBatches")}</option>
              {monthOptions.map((m) => (
                <option key={m} value={m}>{m}</option>
              ))}
            </select>
          </div>
        </div>

        {/* Inventory Flow Summary Bar — always the live/unfiltered totals,
            never affected by the "Inspect month" filter above (§4). */}
        <div className="grid grid-cols-2 gap-3 border-b border-slate-100 bg-slate-50/50 px-6 py-4 sm:grid-cols-5">
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">{t("shopDetail.carriedOver")}</div>
            <div className="mt-1 font-mono text-sm font-semibold text-slate-700">{fmt(carriedOver)}</div>
          </div>
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-wider text-emerald-600">{t("shops.todaysLoad")}</div>
            <div className="mt-1 font-mono text-sm font-semibold text-brand-green">+{fmt(todaysLoaded)}</div>
          </div>
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">{t("shopDetail.totalAvailable")}</div>
            <div className="mt-1 font-mono text-sm font-semibold text-slate-700">{fmt(totalAvailable)}</div>
          </div>
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-wider text-rose-600">{t("shopDetail.soldToday")}</div>
            <div className="mt-1 font-mono text-sm font-semibold text-brand-red">-{fmt(soldToday)}</div>
          </div>
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">{t("shopDetail.netRemaining")}</div>
            <div className="mt-1 font-mono text-sm font-bold text-slate-900">{fmt(netRemaining)}</div>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[900px] border-collapse text-sm">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-100">
              <th className="border-r border-slate-200 px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                {t("shopDetail.colReceivedDateSource")}
              </th>
              <th className="border-r border-slate-200 px-4 py-3 text-left text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                {t("unifiedSale.colProduct")}
              </th>
              <th className="border-r border-slate-200 px-4 py-3 text-right text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                {t("shopDetail.colReceived")}
              </th>
              <th className="border-r border-slate-200 px-4 py-3 text-right text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                {t("shopDetail.colConsumed")}
              </th>
              <th className="border-r border-slate-200 px-4 py-3 text-right text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                {t("shopDetail.colRemaining")}
              </th>
              <th className="px-4 py-3 text-center text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                {t("shopDetail.colStatus")}
              </th>
            </tr>
          </thead>
          <tbody>
            {tableBatches.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-xs text-slate-400">
                  {t("shopDetail.noBatchesForView")}
                </td>
              </tr>
            ) : (
              pagedBatches.map((b, index) => {
                const received = parseFloat(b.quantity_received);
                const remaining = parseFloat(b.quantity_remaining);
                const consumed = received - remaining;
                const depleted = remaining <= 0;
                return (
                  <tr
                    key={b.id}
                    className={`border-b border-slate-100 transition-colors hover:bg-teal/[0.025] ${index % 2 === 0 ? "bg-white" : "bg-slate-50/30"}`}
                  >
                    <td className="border-r border-slate-100 px-4 py-3 font-mono text-xs text-slate-600">
                      {dateOnly(b.transaction_date)} —{" "}
                      {b.source_display_id
                        ? t("shopDetail.loadHash", { id: b.source_display_id })
                        : b.source_type === "manual_add"
                        ? t("shopDetail.manualEntrySource")
                        : t("shopDetail.openingStockSource")}
                      {b.notes && (
                        <div className="mt-0.5 font-sans text-[11px] italic text-slate-400">{b.notes}</div>
                      )}
                    </td>
                    <td className="border-r border-slate-100 px-4 py-3 text-sm text-slate-700">
                      {b.product_name || "—"}
                    </td>
                    <td className="border-r border-slate-100 px-4 py-3 text-right font-mono text-xs text-slate-700">
                      {fmt(received)}
                    </td>
                    <td className="border-r border-slate-100 px-4 py-3 text-right font-mono text-xs text-slate-500">
                      {fmt(consumed)}
                    </td>
                    <td className="border-r border-slate-100 px-4 py-3 text-right font-mono text-xs font-semibold text-slate-900">
                      {fmt(remaining)}
                    </td>
                    <td className="px-4 py-3 text-center">
                      {depleted ? (
                        <span className="inline-flex rounded-md bg-slate-100 px-2 py-1 text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                          {t("shopDetail.depleted", { amount: remaining.toFixed(4) })}
                        </span>
                      ) : (
                        <span className="inline-flex rounded-md bg-emerald-50 px-2 py-1 text-[10px] font-semibold uppercase tracking-wide text-emerald-700">
                          {t("shopDetail.active")}
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

        {pageCount > 1 && (
          <div className="flex items-center justify-between border-t border-slate-200 bg-white px-6 py-3 no-print">
            <span className="font-mono text-[11px] text-slate-500">
              {safePage + 1} / {pageCount} · {tableBatches.length}
            </span>
            <div className="flex gap-2">
              <button onClick={() => setPage(Math.max(0, safePage - 1))} disabled={safePage === 0}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-600 disabled:opacity-40 cursor-pointer">‹</button>
              <button onClick={() => setPage(Math.min(pageCount - 1, safePage + 1))} disabled={safePage >= pageCount - 1}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-600 disabled:opacity-40 cursor-pointer">›</button>
            </div>
          </div>
        )}

        <div className="flex flex-col gap-2 border-t border-slate-200 bg-slate-50/60 px-6 py-3 sm:flex-row sm:items-center sm:justify-between">
          <span className="text-xs text-slate-500">
            {t("shopDetail.oldestBatchFooter")}
          </span>
          <span className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
            {monthFilter ? t("shopDetail.historicView", { month: monthFilter }) : t("shopDetail.liveFifoQueue")}
          </span>
        </div>

      </div>
    </section>
  );
}
