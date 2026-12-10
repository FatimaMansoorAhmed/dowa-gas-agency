"use client";
import { useEffect, useMemo, useState } from "react";
import { X, Search, Banknote, Printer, Share2, Trash2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Th, Td, Eyebrow, BalanceTag, Button } from "./ui";
import Pagination from "./Pagination";
import { api, apiErrorMessage } from "@/lib/api";
import { pkr, fmtTime, resolveAccountLabel } from "@/lib/format";
import { supplyCustomerDeleteMessage } from "@/lib/deleteConfirm";
import type { Company, PaymentAccount, ShopSupplyCustomer, ShopSupplyCustomerLedgerOut, ShopSupplyCustomerLedgerRow, ExpenseCategory, Employee } from "@/lib/types";

// § Employee Salary Tracking — resolves settlement_home_expense_category_id/
// settlement_home_expense_employee_id into readable names, same convention
// as app/shops/[id]/page.tsx's resolveHomeExpenseLabel; falls back to the
// raw settlement_home_expense_description for historical rows.
function resolveHomeExpenseLabel(
  row: ShopSupplyCustomerLedgerRow,
  categories: ExpenseCategory[],
  employees: Employee[],
  t: (key: string, options?: Record<string, any>) => string
): string {
  const catId = row.settlement_home_expense_category_id;
  if (catId) {
    const cat = categories.find((c) => c.id === catId);
    const empId = row.settlement_home_expense_employee_id;
    const emp = empId ? employees.find((e) => e.id === empId) : undefined;
    const catName = cat?.name || t("shopDetail.homeExpense");
    return emp ? `${catName} · ${emp.name}` : catName;
  }
  return row.settlement_home_expense_description || t("shopDetail.homeExpense");
}

// Settlement Routing breakdown for a Payment Only collection (§ Payment
// Only mode) — mirrors app/shops/[id]/page.tsx's renderShopSaleSettlement
// Breakdown/resolveShopSaleRoutedLabel, kept as its own small local copy
// since this modal has no shared import path to that file's component-local
// helpers and its own row shape (ShopSupplyCustomerLedgerRow) is simpler
// (no cash_impact/amount_received — payment_amount IS the full amount).
function resolveRoutedLabel(
  row: ShopSupplyCustomerLedgerRow,
  companies: Company[],
  accounts: PaymentAccount[],
  t: (key: string, options?: Record<string, any>) => string
): string {
  if (!row.settlement_destination_type) return "—";
  if (row.settlement_destination_type === "plant") {
    const plant = companies.find((c) => c.id === row.settlement_target_plant_id);
    return plant ? t("payments.plantLabel", { name: plant.name }) : t("payments.plantSettlementBadge");
  }
  if (row.settlement_account_id) return resolveAccountLabel(row.settlement_account_id, accounts);
  return t("payments.accountSettlementBadge");
}

// One chip label per multi-line Expense entry — mirrors app/shops/[id]/page.tsx's
// resolveHomeExpenseLineLabel (category name, plus the employee for Salary).
function resolveHomeExpenseLineLabel(
  line: { category_id: string; employee_id: string | null; description: string | null },
  categories: ExpenseCategory[],
  employees: Employee[],
  t: (key: string, options?: Record<string, any>) => string
): string {
  const cat = categories.find((c) => c.id === line.category_id);
  const emp = line.employee_id ? employees.find((e) => e.id === line.employee_id) : undefined;
  const catName = cat?.name || line.description || t("shopDetail.homeExpense");
  return emp ? `${catName} · ${emp.name}` : catName;
}

function SettlementBreakdown({
  row, companies, accounts, t, categories = [], employees = [],
}: {
  row: ShopSupplyCustomerLedgerRow;
  companies: Company[];
  accounts: PaymentAccount[];
  t: (key: string, options?: Record<string, any>) => string;
  categories?: ExpenseCategory[];
  employees?: Employee[];
}) {
  // A sale row with home_expense_lines uses those (one chip per line) as the
  // source of truth; a legacy/payment row reads the single scalar amount.
  const lines = row.home_expense_lines || [];
  const homeExpenseAmount = lines.length > 0
    ? lines.reduce((sum, l) => sum + Number(l.amount), 0)
    : Number(row.settlement_home_expense_amount || "0");
  const ownerDrawingsAmount = Number(row.settlement_owner_drawings_amount || "0");
  // payment_amount is what was actually collected on this row (the payment
  // itself, or the amount received at the point of a sale).
  const netSettlementAmount = parseFloat(row.payment_amount) - homeExpenseAmount - ownerDrawingsAmount;
  const parts: Array<{ label: string; value: string }> = [];
  if (lines.length > 0) {
    for (const line of lines) {
      const amt = Number(line.amount);
      if (amt <= 0) continue;
      parts.push({ label: resolveHomeExpenseLineLabel(line, categories, employees, t), value: pkr(amt) });
    }
  } else if (homeExpenseAmount > 0) {
    parts.push({ label: resolveHomeExpenseLabel(row, categories, employees, t), value: pkr(homeExpenseAmount) });
  }
  if (ownerDrawingsAmount > 0) {
    parts.push({ label: t("shopDetail.ownerDrawings"), value: pkr(ownerDrawingsAmount) });
  }
  if (netSettlementAmount > 0 && row.settlement_destination_type) {
    parts.push({ label: t("shopDetail.routedTo"), value: resolveRoutedLabel(row, companies, accounts, t) });
  }
  if (!parts.length) return <span className="text-slate-400">—</span>;
  return (
    <div className="flex flex-wrap items-center gap-1 text-[10px] leading-tight">
      {parts.map((part, index) => (
        <span key={`${part.label}-${index}`} className="inline-flex max-w-[220px] items-center gap-1.5 rounded-md bg-slate-100 px-1.5 py-1">
          <span className="min-w-0 truncate text-slate-500">{part.label}</span>
          <span className="shrink-0 font-mono font-semibold text-slate-800">{part.value}</span>
        </span>
      ))}
    </div>
  );
}

/** Supply Customer Ledger (§ Shop Customer Ledger) — the shop-scoped mirror
 * of the main Customer Ledger page, scaled down to a modal since a shop's
 * own customer book is a small, secondary concern off the Shop Detail page
 * rather than a top-level nav item. All-time, not month-scoped — see
 * GET /shops/customers/{id}/ledger's docstring for why. Read-only: to
 * receive a payment, this closes and hands off to the existing
 * RecordSupplyCustomerPaymentModal via onReceivePayment, rather than
 * stacking two modals. */
export default function SupplyCustomerLedgerModal({
  customers,
  initialCustomerId,
  onClose,
  onReceivePayment,
  onDeleted,
}: {
  customers: ShopSupplyCustomer[];
  initialCustomerId?: string;
  onClose: () => void;
  onReceivePayment: (customer: ShopSupplyCustomer) => void;
  onDeleted?: () => void;
}) {
  const { t } = useTranslation();
  const [search, setSearch] = useState("");
  const [selectedId, setSelectedId] = useState(initialCustomerId || customers[0]?.id || "");
  const [ledger, setLedger] = useState<ShopSupplyCustomerLedgerOut | null>(null);
  const [loading, setLoading] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [shareStatus, setShareStatus] = useState<{ type: "info" | "error"; msg: string } | null>(null);
  // Settlement Routing breakdown (§ Payment Only mode) — needed to resolve
  // a "routed to" plant/account label, same as the Shop Detail page.
  const [companies, setCompanies] = useState<Company[]>([]);
  const [accounts, setAccounts] = useState<PaymentAccount[]>([]);
  const [categories, setCategories] = useState<ExpenseCategory[]>([]);
  const [employees, setEmployees] = useState<Employee[]>([]);

  useEffect(() => {
    api.companies.list().then(setCompanies).catch(() => {});
    api.paymentAccounts.list().then(setAccounts).catch(() => {});
    api.expenseCategories.list().then(setCategories).catch(() => {});
    api.employees.list().then(setEmployees).catch(() => {});
  }, []);

  useEffect(() => {
    if (!selectedId) { setLedger(null); return; }
    setLoading(true);
    setShareStatus(null);
    api.shops.customers.ledger(selectedId)
      .then(setLedger)
      .finally(() => setLoading(false));
  }, [selectedId]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return customers;
    return customers.filter((c) => c.name.toLowerCase().includes(q) || (c.mobile || "").includes(q));
  }, [customers, search]);

  const selected = customers.find((c) => c.id === selectedId) || null;

  // Client-side pagination (10/page), display only — Statement download/share use the
  // backend's full-customer PDF. Page resets on customer switch; safePage steps back if
  // a deletion/correction leaves the current page empty.
  const LEDGER_PAGE_SIZE = 10;
  const [ledgerPage, setLedgerPage] = useState(1);
  useEffect(() => { setLedgerPage(1); }, [selectedId]);
  const ledgerRows = ledger?.rows ?? [];
  const ledgerPageCount = Math.max(1, Math.ceil(ledgerRows.length / LEDGER_PAGE_SIZE));
  const ledgerSafePage = Math.min(ledgerPage, ledgerPageCount);
  const pagedLedgerRows = ledgerRows.slice((ledgerSafePage - 1) * LEDGER_PAGE_SIZE, ledgerSafePage * LEDGER_PAGE_SIZE);

  // Delete Supply Customer — owner-only on the server; the confirm text
  // states the exact balance being written off. History stays.
  const handleDelete = async () => {
    if (!selected) return;
    if (!window.confirm(supplyCustomerDeleteMessage(t, selected))) return;
    try {
      await api.shops.customers.remove(selected.id);
      setSelectedId("");
      onDeleted?.();
    } catch (e) {
      alert(apiErrorMessage(e, t("deleteEntity.failed")));
    }
  };

  // Send via WhatsApp (client-side only) — same mechanism every other
  // statement in the app already uses (frontend/app/customer-ledger/
  // page.tsx's shareStatement): fetch the same backend-rendered PDF the
  // "Download Statement" link opens, then hand it to the device's native
  // share sheet (mobile) or download+wa.me draft (desktop).
  const shareStatement = async () => {
    if (!selected) return;
    setShareStatus(null);
    setSharing(true);
    try {
      const res = await fetch(api.shops.customers.statementUrl(selected.id), { credentials: "include" });
      if (!res.ok) throw new Error(t("customerLedger.shareWhatsappError"));
      const blob = await res.blob();
      const filename = `Statement-${selected.name}.pdf`;
      const file = new File([blob], filename, { type: "application/pdf" });
      const shareText = t("modals.shareWhatsappSupplyCustomerText", { name: selected.name });

      let canShareFile = false;
      try {
        canShareFile =
          typeof navigator.canShare === "function" &&
          typeof navigator.share === "function" &&
          navigator.canShare({ files: [file] });
      } catch {
        canShareFile = false;
      }

      if (canShareFile) {
        try {
          await navigator.share({ files: [file], title: filename, text: shareText });
        } catch (err) {
          if (err instanceof Error && err.name !== "AbortError") throw err;
        }
        return;
      }

      const blobUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = blobUrl;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(blobUrl);

      window.open(`https://wa.me/?text=${encodeURIComponent(shareText)}`, "_blank", "noopener,noreferrer");
      setShareStatus({ type: "info", msg: t("customerLedger.shareWhatsappFallbackInstruction") });
    } catch (err) {
      setShareStatus({ type: "error", msg: err instanceof Error ? err.message : t("customerLedger.shareWhatsappError") });
    } finally {
      setSharing(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-[rgba(11,33,56,0.5)] p-3 sm:p-5 flex items-center justify-center"
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      {/* § Supply Customer Ledger modal size — was max-w-5xl (1024px), too
          compact once the statement buttons + full 7-column table (Date/
          ID/Description/Rate/Amount/Payment/Balance) both live in the
          header/body; matches TransactionHistoryModal's own size exactly
          (frontend/app/shops/[id]/page.tsx) for consistency between the
          two "browse a ledger" modals. w-full + the overlay's own p-3
          sm:p-5 gutter (unchanged) still keep this fully responsive down
          to small screens — only the upper bound grew. */}
      <div className="w-[96vw] max-w-[1440px] max-h-[92vh] overflow-hidden bg-white rounded-xl shadow-2xl flex flex-col">
        <div className="flex items-center justify-between px-5 py-4 border-b border-hairline shrink-0">
          <div>
            <Eyebrow>{t("modals.supplyCustomerLedger")}</Eyebrow>
            <div className="font-body text-xs text-steel mt-1">
              {t("modals.supplyCustomerLedgerCaption")}
            </div>
          </div>
          <button type="button" onClick={onClose} className="p-2 rounded-md hover:bg-paper text-steel hover:text-ink" title={t("unifiedSale.close")}>
            <X size={18} />
          </button>
        </div>

        <div className="flex-1 min-h-0 flex flex-col sm:flex-row overflow-hidden">
          {/* Customer list */}
          <div className="w-full sm:w-[200px] shrink-0 border-b sm:border-b-0 sm:border-r border-hairline flex flex-col overflow-hidden max-h-[220px] sm:max-h-none">
            <div className="p-3 border-b border-hairline">
              <div className="relative">
                <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-steel" />
                <input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder={t("modals.searchCustomersPlaceholder")}
                  className="w-full pl-7 pr-2.5 py-1.5 bg-paper border border-hairline rounded-md text-xs font-body text-ink focus:outline-none focus:border-teal"
                />
              </div>
            </div>
            <div className="flex-1 overflow-y-auto">
              {filtered.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => setSelectedId(c.id)}
                  className={`w-full text-left px-3 py-2.5 border-b border-hairline/60 transition-colors ${c.id === selectedId ? "bg-teal/10" : "hover:bg-paper"}`}
                >
                  <div className="font-body text-[12.5px] font-semibold text-ink truncate">{c.name}</div>
                  <div className="mt-0.5 flex items-center justify-between gap-2">
                    <span className="font-mono text-[10px] text-steel">{c.mobile || t("shopDetail.noMobile")}</span>
                    <span className="font-mono text-[11px] font-semibold text-ink">{pkr(c.current_balance)}</span>
                  </div>
                </button>
              ))}
              {!filtered.length && (
                <div className="p-4 text-center text-steel font-body text-[12px]">{t("modals.noCustomersFound")}</div>
              )}
            </div>
          </div>

          {/* Ledger detail */}
          <div className="flex-1 min-w-0 overflow-y-auto p-4 sm:p-5">
            {!selected && (
              <div className="text-center text-steel font-body text-sm py-12">{t("modals.selectCustomerToViewLedger")}</div>
            )}
            {selected && (
              <>
                <div className="flex items-start justify-between gap-4 flex-wrap">
                  <div>
                    <div className="font-display text-lg font-bold text-ink">{selected.name}</div>
                    <div className="mt-1 font-body text-xs text-steel">
                      {[selected.mobile, selected.address].filter(Boolean).join(" · ") || t("modals.noContactDetails")}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <a
                      href={api.shops.customers.statementUrl(selected.id)}
                      target="_blank"
                      rel="noreferrer"
                      title={t("shopDetail.downloadStatementTitle")}
                      className="inline-flex items-center gap-1.5 rounded-md border border-hairline px-3 py-2 text-xs font-semibold text-ink hover:bg-paper"
                    >
                      <Printer size={13} /> {t("shopDetail.downloadStatement")}
                    </a>
                    <Button variant="outline" onClick={shareStatement} disabled={sharing}>
                      <Share2 size={13} /> {sharing ? t("customerLedger.sharingWhatsapp") : t("customerLedger.shareWhatsapp")}
                    </Button>
                    {parseFloat(selected.current_balance) > 0 && (
                      <button
                        type="button"
                        onClick={() => onReceivePayment(selected)}
                        className="inline-flex items-center gap-1.5 rounded-md bg-emerald-50 hover:bg-emerald-100 px-3 py-2 text-xs font-semibold text-emerald-700"
                      >
                        <Banknote size={13} /> {t("customerLedger.receivePayment")}
                      </button>
                    )}
                    <Button variant="outline" onClick={handleDelete}>
                      <Trash2 size={13} /> {t("deleteEntity.delete")}
                    </Button>
                  </div>
                </div>

                {shareStatus && (
                  <div
                    className={`mt-3 font-body text-[12.5px] px-3 py-2 rounded-md border ${
                      shareStatus.type === "info"
                        ? "bg-[#EAF6F6] text-tealdeep border-[#BFE3E3]"
                        : "bg-red-50 text-red-600 border-red-200"
                    }`}
                  >
                    {shareStatus.msg}
                  </div>
                )}

                {loading && <div className="mt-6 text-center text-steel font-body text-sm">{t("modals.loadingLedger")}</div>}

                {!loading && ledger && (
                  <>
                    <div className="mt-4 grid grid-cols-2 sm:grid-cols-5 gap-3">
                      <div className="rounded-lg border border-hairline bg-panel p-3">
                        <div className="font-mono text-[9.5px] uppercase text-steel">{t("customerLedger.openingBalance")}</div>
                        <div className="mt-1 font-mono text-sm font-semibold text-ink">{pkr(ledger.opening_balance)}</div>
                      </div>
                      <div className="rounded-lg border border-hairline bg-panel p-3">
                        <div className="font-mono text-[9.5px] uppercase text-steel">{t("modals.totalSalesCredit")}</div>
                        <div className="mt-1 font-mono text-sm font-semibold text-ink">{pkr(ledger.total_sales)}</div>
                      </div>
                      <div className="rounded-lg border border-hairline bg-panel p-3">
                        <div className="font-mono text-[9.5px] uppercase text-steel">{t("modals.collectedAtSale")}</div>
                        <div className="mt-1 font-mono text-sm font-semibold text-slate-600">{pkr(ledger.total_collected_at_sale)}</div>
                      </div>
                      <div className="rounded-lg border border-hairline bg-panel p-3">
                        <div className="font-mono text-[9.5px] uppercase text-steel">{t("customerLedger.totalPayments")}</div>
                        <div className="mt-1 font-mono text-sm font-semibold text-[#1E8A5F]">{pkr(ledger.total_payments)}</div>
                      </div>
                      <div className="rounded-lg border border-teal/30 bg-teal/5 p-3">
                        <div className="font-mono text-[9.5px] uppercase text-teal">{t("modals.closingBalance")}</div>
                        <div className="mt-1"><BalanceTag amount={ledger.closing_balance} /></div>
                      </div>
                    </div>

                    {/* Fits the pane with no horizontal scroll: table-auto, compact cells,
                        wrapping Date/Description/Settlement + headers; nowrap only on ID and the
                        numeric columns (4-9 Rate..Payment, 11 Balance) so figures never break. */}
                    <div className="mt-5 overflow-x-auto [&_th]:!px-2 [&_td]:!px-2 [&_th]:!text-[10px] [&_th]:whitespace-normal [&_th]:leading-tight [&_td]:!text-xs [&_td]:whitespace-normal [&_td]:leading-snug [&_td:nth-child(2)]:whitespace-nowrap [&_td:nth-child(n+4):nth-child(-n+9)]:whitespace-nowrap [&_td:nth-child(11)]:whitespace-nowrap [&_td:nth-child(3)]:min-w-[130px]">
                      <table className="w-full table-auto border-collapse">
                        <thead>
                          <tr className="border-b border-hairline text-left">
                            <Th>{t("customerLedger.colDate")}</Th>
                            <Th>{t("customerLedger.colId")}</Th>
                            <Th>{t("customerLedger.colDescription")}</Th>
                            <Th right>{t("customerLedger.colRate")}</Th>
                            <Th right>{t("shopDetail.colBoardRateKg")}</Th>
                            <Th right>{t("customerLedger.colDiscount")}</Th>
                            <Th right>{t("customerLedger.colGst")}</Th>
                            <Th right>{t("modals.colRemainingAmount")}</Th>
                            <Th right>{t("customerLedger.colPayment")}</Th>
                            <Th>{t("shopDetail.colSettlementBreakdown")}</Th>
                            <Th right>{t("customerLedger.colBalance")}</Th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-hairline">
                          {pagedLedgerRows.map((r) => (
                            <tr key={r.ref_id} className="hover:bg-paper/60 transition-colors">
                              <Td mono>{fmtTime(r.date)}</Td>
                              <Td mono>{r.display_id}</Td>
                              <Td>{r.description}</Td>
                              <Td right mono color="#8E8E93">{r.rate ? pkr(r.rate) : "—"}</Td>
                              {/* § Board Rate column — always per-KG
                                  (board_rate_per_kg_used), unlike `rate`
                                  above which is unit-relative (a cylinder-
                                  unit row's rate is sale_rate_per_cylinder,
                                  not a rate/kg at all). */}
                              <Td right mono color="#8E8E93">{r.board_rate_per_kg ? `${pkr(r.board_rate_per_kg)}/kg` : "—"}</Td>
                              <Td right mono>{r.discount_amount && parseFloat(r.discount_amount) > 0 ? pkr(r.discount_amount) : "—"}</Td>
                              <Td right>
                                {r.gst_rate && parseFloat(r.gst_rate) > 0 ? (
                                  <span title={`${t("customerLedger.colGst")}: ${r.gst_rate}%`}>
                                    {r.gst_rate}% · {pkr(r.gst_amount || "0")}
                                  </span>
                                ) : (
                                  "—"
                                )}
                              </Td>
                              <Td right mono>{parseFloat(r.sale_amount) ? pkr(r.sale_amount) : "—"}</Td>
                              <Td right mono color="#1E8A5F">{parseFloat(r.payment_amount) ? pkr(r.payment_amount) : "—"}</Td>
                              <Td>
                                <SettlementBreakdown row={r} companies={companies} accounts={accounts} t={t} categories={categories} employees={employees} />
                              </Td>
                              <Td right mono bold>{pkr(r.running_balance)}</Td>
                            </tr>
                          ))}
                          {!ledger.rows.length && (
                            <tr><td colSpan={11} className="text-steel font-body text-[13px] py-6 text-center">{t("modals.noTransactionsYetForCustomer")}</td></tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                    <Pagination page={ledgerSafePage} pageSize={LEDGER_PAGE_SIZE} total={ledgerRows.length} onPage={setLedgerPage} noun={t("pagination.transactions", { defaultValue: "transactions" })} />
                  </>
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
