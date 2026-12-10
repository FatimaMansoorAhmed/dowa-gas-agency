export type Company = {
  id: string;
  name: string;
  mobile: string | null;
  opening_balance: string;
  opening_balance_date: string;
  current_balance: string;
  opening_balance_month: string;
  last_overpayment_amount: string | null;
  last_overpayment_date: string | null;
  account_credit: string;
  hidden_from_rate_dashboard: boolean;
};

export type Party = { id: string; company_id: string; name: string };

export type RateEntry = {
  id: string;
  company_id: string;
  // Optional — some real plants have no party at all (§ Party optional).
  party_id: string | null;
  rate_118: string;
  rate_454: string;
  entered_by: string;
  timestamp: string;
};

export type Customer = {
  id: string;
  display_id: string;
  name: string;
  mobile: string;
  alt_mobile: string | null;
  shop_name: string | null;
  address: string | null;
  city_area: string | null;
  opening_balance: string;
  opening_balance_date: string;
  current_balance: string;
  status: "active" | "inactive";
  created_at: string;
  last_transaction_at: string | null;
  opening_balance_month: string;
  last_overpayment_amount: string | null;
  last_overpayment_date: string | null;
  account_credit: string;
  cylinder_balance_118: string;
  cylinder_balance_454: string;
  empty_cylinders: string;
  empty_cylinders_118: string;
  empty_cylinders_454: string;
  // Cross/PSO breakdown within each size — cross + pso == the size total
  // above for any customer entered through the typed flow; 0/0 for
  // customers created before this feature existed (their size total is
  // preserved but unclassified).
  empty_cylinders_118_cross: string;
  empty_cylinders_118_pso: string;
  empty_cylinders_454_cross: string;
  empty_cylinders_454_pso: string;
  // "individual" (default, the original meaning of this table) | "shop" —
  // a Shop IS a Customer row (§ Shop Management), reusing the entire
  // Sale/Payment/Customer-Ledger pipeline for the money side unchanged.
  customer_type: "individual" | "shop";
  // § Add Filled Cylinder Stock — one-time-only; meaningless/unused for
  // customer_type != "shop".
  initial_stock_added: boolean;
};

export type Product = { id: string; name: string; weight_kg: string; active: string };

export type AccountType = "office_cash" | "owner_home" | "dowa_account" | "shop_cash";

export type PaymentAccount = {
  id: string;
  name: string;
  kind: "cash" | "bank";
  account_type?: AccountType;
  // Shop Cash Money Routing — set only for a shop's own "shop_cash"
  // account, scoping it to that one shop. Null for every global account
  // (Office Cash, Home Cash, Dowa Account, ...).
  shop_id?: string | null;
  opening_balance: string;
  current_balance: string;
  active: string;
};

export type AccountTransferResult = {
  from_account: PaymentAccount;
  to_account: PaymentAccount;
};

// Persisted audit-trail row for one internal transfer between two
// PaymentAccount rows — distinct from AccountTransferResult (the create
// endpoint's response shape).
export type AccountTransferRecord = {
  id: string;
  date: string;
  from_account_id: string;
  to_account_id: string;
  amount: string;
  notes: string | null;
  entered_by: string;
  created_at: string;
};

export type ExpenseCategory = { id: string; name: string; description: string | null; active: string; is_system: boolean };

// Ledger Corrections (§1) — present on Sale/Payment/Purchase/CompanyPayment.
// corrected_from_id points at the ORIGINAL row this one replaces; the
// original itself gets status="corrected" plus the other 3 fields.
export type CorrectionFields = {
  corrected_by?: string | null;
  corrected_at?: string | null;
  correction_reason?: string | null;
  corrected_from_id?: string | null;
};

export type Sale = {
  customer_label?: string | null; // Delete Customer snapshot — set only once the customer is gone
  company_label?: string | null; // Delete Company snapshot — set only once the plant is gone
  id: string; display_id: string; date: string;
  customer_id: string; product_id: string; company_id: string | null;
  quantity: string; weight_per_cylinder: string; total_kg: string;
  rate_per_kg: string | null; rate_per_cylinder: string | null; total_amount: string;
  gate_pass_no: string | null; vehicle_no: string | null; notes: string | null;
  status: string; entered_by: string; created_at: string;
  unified_sale_id?: string | null;
  // Emergency Transfer (§ Shop — Emergency Transfer) — set only when this
  // Sale's cylinders were drawn from a shop's own stock instead of a new
  // plant Load; null for every ordinary sale.
  emergency_transfer_shop_id?: string | null;
  // GST on Sale (optional, locked at entry) — grand_total (total_amount +
  // gst_amount) is what's actually charged to the customer's balance/
  // ledger; total_amount stays excl.-GST for Dashboard/P&L/Tonnage.
  gst_enabled?: boolean;
  gst_rate?: string | null;
  gst_amount?: string;
  discount_enabled?: boolean;
  discount_rate?: string | null;
  discount_amount?: string;
  grand_total?: string;
} & CorrectionFields;

export type Payment = {
  customer_label?: string | null; // Delete Customer snapshot — set only once the customer is gone
  id: string; display_id: string; date: string;
  customer_id: string; sale_id: string | null;
  amount: string; method: string; account_id: string | null;
  // Shop Cash Money Routing (§3) — which account the money came FROM
  // before landing in account_id. Null for an ordinary customer's payment.
  source_account_id?: string | null;
  reference_no: string | null; received_by: string | null; notes: string | null;
  excess_amount: string | null; status: string; entered_by: string; created_at: string;
  unified_sale_id?: string | null;
  // Present only on rows created via /payment-receipts (destination routing) —
  // null/undefined on ordinary quick-pay rows from /payments.
  destination_type?: DestinationType | null;
  target_plant_id?: string | null;
  account_category?: string | null;
  net_settlement_amount?: string | null;
  // Resolved server-side from the linked Expense/OwnerDrawings child rows
  // (§ Part B, destination labeling) — "0" unless this receipt's amount
  // was routed there. Present only on rows from /payment-receipts.
  home_expense_amount?: string;
  owner_drawings_amount?: string;
} & CorrectionFields;

export type Expense = {
  id: string; display_id: string; date: string; category_id: string | null;
  amount: string; account_id: string | null; method: string;
  description: string | null; vendor: string | null; reference_no: string | null;
  status: string; entered_by: string; created_at: string;
  unified_sale_id?: string | null;
  source_shop_sale_id?: string | null;
  source_shop_cash_transfer_id?: string | null;
  source_shop_customer_payment_id?: string | null;
  // Set only when this expense was funded straight out of a customer's
  // payment (bypassing a Dowa account) — null for ordinary account-funded expenses.
  customer_id?: string | null;
  customer_name?: string | null;
  // § Shop Expense/Withdrawal Attribution — set only for a shop-sourced
  // row (shop_id set) that was entered alongside a known supply customer /
  // sale. customer_name above is shared for display either way; this id
  // specifically is a ShopSupplyCustomer.id, not a Customer.id.
  shop_supply_customer_id?: string | null;
  shop_sale_display_id?: string | null;
  // Dashboard P&L / Shop Expense integration (§ Dashboard) — set only for
  // a row dual-written from a Shop's own Record Expense form.
  shop_id?: string | null;
  shop_name?: string | null;
  // § Delete Shop — permanent snapshot once the shop/sale/transfer/payment
  // this row came from is gone; shop_name already falls back to this
  // server-side, exposed here too for any caller that wants the raw label.
  shop_origin_label?: string | null;
  // § Employee Salary Tracking — set only when category is "Salary".
  employee_id?: string | null;
  employee_name?: string | null;
};

export type LedgerRow = {
  date: string; kind: "sale" | "payment" | "unified_sale" | "empty_cylinder_sale" | "cylinder_transaction" | "cylinder_return_out" | "cylinder_return_in"; ref_id: string; display_id: string;
  description: string; sale_amount: string; payment_amount: string; running_balance: string;
  qty_118: string; qty_454: string; qty_empty: string;
  cyl_out: string; cyl_in: string;
  entered_by: string;
  // True only for "sale"/"payment" rows — the two kinds the Correct action
  // applies to (§1 Scope).
  correctable: boolean;
  // Rate column (§3) — null for "payment" and other non-Sale kinds.
  // "unified_sale" carries per-item rates instead (a batch can span
  // several products/rates) — never a single blended figure.
  rate_per_cylinder?: string | null;
  rate_per_kg?: string | null;
  unified_sale_rates?: string[] | null;
  // GST on Sale (§ GST on Sale) — set only for "sale"/"unified_sale" rows
  // with GST applied; sale_amount above is already grand_total-inclusive.
  gst_rate?: string | null;
  gst_amount?: string;
  discount_amount?: string;
};

// One superseded (status="corrected") original transaction, kept for the
// read-only Correction History panel (§1) — never mixed into `rows` above.
export type CorrectionHistoryRow = {
  kind: "sale" | "payment" | "purchase" | "company_payment"
    | "customer_opening_balance" | "company_opening_balance" | "shop_opening_cash";
  date: string; ref_id: string; display_id: string; description: string;
  original_amount: string; correction_reason: string;
  corrected_by: string; corrected_at: string;
  corrected_display_id: string | null;
};

export type CustomerLedgerSummary = {
  customer: Customer; month: string;
  opening_balance: string; total_sales: string; total_payments: string;
  total_118: string; total_454: string; total_kg: string; total_ton: string; total_transactions: number;
  closing_balance: string; flagged: boolean; rows: LedgerRow[];
  corrections: CorrectionHistoryRow[];
};

export type CustomerFlag = {
  customer: Customer;
  month: string;
  opening_balance: string;
  closing_balance: string;
  flagged: boolean;
};

export type Purchase = {
  company_label?: string | null; // Delete Company snapshot — set only once the plant is gone
  id: string; display_id: string; date: string;
  company_id: string; product_id: string;
  quantity: string; weight_per_cylinder: string; total_kg: string;
  rate_per_kg: string | null; rate_per_cylinder: string | null;
  additional_charges: string; transport_charges: string; other_charges: string;
  total_amount: string;
  gate_pass_no: string | null; vehicle_no: string | null;
  driver_name: string | null; driver_contact: string | null; notes: string | null;
  status: string; entered_by: string; created_at: string;
  unified_sale_id?: string | null;
} & CorrectionFields;

export type CompanyPayment = {
  company_label?: string | null; // Delete Company snapshot — set only once the plant is gone
  id: string; display_id: string; date: string;
  company_id: string; purchase_id: string | null;
  amount: string; method: string; account_id: string;
  reference_no: string | null; paid_by: string | null; notes: string | null;
  excess_amount: string | null; status: string; entered_by: string; created_at: string;
} & CorrectionFields;

export type CompanyLedgerRow = {
  date: string; kind: "purchase" | "payment" | "unified_sale"; ref_id: string; display_id: string;
  description: string; purchase_amount: string; payment_amount: string; running_balance: string;
  qty_118: string; qty_454: string;
  // The specific vehicle for this individual purchase/unified-sale
  // transaction — absent for payment rows.
  vehicle_no?: string | null;
  entered_by: string;
  // True only for "purchase"/"payment" rows — see LedgerRow.correctable.
  correctable: boolean;
};

export type CompanyLedgerSummary = {
  company: Company; month: string;
  opening_balance: string; total_purchases: string; total_payments: string;
  total_118: string; total_454: string; total_kg: string; total_ton: string; total_transactions: number;
  closing_balance: string; rows: CompanyLedgerRow[];
  corrections: CorrectionHistoryRow[];
};

export type PlantLedgerSummaryRow = {
  company: Company;
  opening_balance: string; total_118: string; total_454: string; total_kg: string;
  total_purchases: string; total_payments: string; closing_balance: string;
  // Vehicle from the most recent Purchase this plant received this month.
  vehicle_no?: string | null;
};

// ---------- Employee Salary Tracking ----------

export type Employee = {
  id: string;
  name: string;
  monthly_salary: string;
  status: "active" | "inactive";
  opening_balance: string;
  opening_balance_month: string;
  current_balance: string;
  entered_by: string;
  created_at: string;
};

export type EmployeeLedgerRow = {
  date: string;
  kind: "accrual" | "payment";
  ref_id: string;
  display_id: string;
  description: string;
  accrued_amount: string;
  paid_amount: string;
  running_balance: string;
  entered_by: string;
};

export type EmployeeLedgerSummary = {
  employee: Employee;
  month: string;
  opening_balance: string;
  total_accrued: string;
  total_paid: string;
  closing_balance: string;
  rows: EmployeeLedgerRow[];
};

export type CylinderTransaction = {
  id: string; display_id: string; date: string;
  customer_id: string; product_id: string; sale_id: string | null;
  qty_out: string; qty_in: string;
  notes: string | null; status: string; entered_by: string; created_at: string;
};

export type CylinderBalance = { customer_id: string; product_id: string; balance: string };

export type User = {
  id: string;
  name: string;
  email: string;
  role: "owner" | "staff";
  status: "pending" | "active" | "suspended" | "rejected";
  email_verified: boolean;
  created_at: string;
  approved_at: string | null;
  approved_by: string | null;
  last_login_at: string | null;
};

export type UserAccessAuditRow = {
  id: string;
  user_id: string | null;
  action: string;
  performed_by: string | null;
  reason: string | null;
  created_at: string;
};

/* --- Naye Types (Unified Sale & Payment System) --- */

export type OwnerDrawing = {
  id: string;
  display_id: string;
  date: string;
  amount: string;
  account_id: string | null;
  notes: string | null;
  unified_sale_id: string | null;
  source_shop_sale_id?: string | null;
  source_shop_cash_transfer_id?: string | null;
  source_shop_customer_payment_id?: string | null;
  // Dashboard P&L / Shop Expense integration (§ Dashboard) — same
  // convention as Expense.shop_id/shop_name above.
  shop_id?: string | null;
  shop_name?: string | null;
  // § Delete Shop — same convention as Expense.shop_origin_label above.
  shop_origin_label?: string | null;
  // § Shop Expense/Withdrawal Attribution — same convention as
  // Expense.customer_name/shop_supply_customer_id/shop_sale_display_id above.
  customer_id?: string | null;
  customer_name?: string | null;
  shop_supply_customer_id?: string | null;
  shop_sale_display_id?: string | null;
  // Payment Receipt / Cylinder Return "cash" mode (§ Cash Management —
  // Owner Drawings Audit Ledger visibility) — set only when this row was
  // auto-created via /payment-receipts or /cylinder-returns.
  source_payment_id?: string | null;
  source_payment_display_id?: string | null;
  status: string;
  entered_by: string;
  created_at: string;
};

export type OwnerCapitalDestination = "account" | "plant";

export type OwnerCapital = {
  id: string;
  display_id: string;
  date: string;
  amount: string;
  destination_type: OwnerCapitalDestination;
  account_id: string | null;
  target_plant_id: string | null;
  notes: string | null;
  status: string;
  entered_by: string;
  created_at: string;
};

export type UnifiedSaleItem = {
  product_id: string;
  quantity: number;
  purchase_rate: number;
  selling_rate: number;
};

export type DestinationType = "plant" | "account";

export type UnifiedSaleSettlement = {
  total_credit_received: number;
  cash_received?: number;
  cash_account_id?: string;
  home_expense_amount: number;
  home_expense_category_id?: string;
  owner_drawings_amount: number;
  // Flexible Destination Routing
  destination_type?: DestinationType;
  target_plant_id?: string;
  account_id?: string;
  payment_reference?: string;
};

export type ApprovalStatus = "pending" | "approved" | "cancelled";

export type UnifiedSaleBatch = {
  customer_label?: string | null; // Delete Customer snapshot — set only once the customer is gone
  company_label?: string | null; // Delete Company snapshot — set only once the plant is gone
  id: string;
  display_id: string;
  date: string;
  customer_id: string;
  // null for a Payment-Only batch (§ Payment-Only Pending Approval) — no
  // purchase plant, no items. This is the discriminator the Unified Sale
  // page uses to tell a Payment-Only entry apart from a Full Sale.
  company_id: string | null;
  total_selling_amount: string;
  total_purchase_amount: string;
  delivery_charges: string;
  total_credit_received: string;
  net_plant_payment: string;
  home_expense_amount: string;
  owner_drawings_amount: string;
  destination_type?: DestinationType;
  target_plant_id?: string | null;
  account_id?: string | null;
  vehicle_no?: string | null;
  gate_pass_no?: string | null;
  notes?: string | null;
  payment_reference?: string | null;
  // GST on Sale, extended to Unified Sale (optional, locked at entry) —
  // grand_total (total_selling_amount + gst_amount) is what's posted to
  // the customer's balance/ledger; total_selling_amount stays excl.-GST.
  gst_enabled?: boolean;
  gst_rate?: string | null;
  gst_amount?: string;
  discount_enabled?: boolean;
  discount_rate?: string | null;
  discount_amount?: string;
  grand_total?: string;
  qty_11_8kg: string;
  qty_45_4kg: string;
  total_kg: string;
  // Legacy aggregate — "approved" only once both sale_status and
  // payment_status are approved. Prefer the two fields below for the
  // Unified Sale page's independent Sale/Payment workflow.
  status: ApprovalStatus;
  approved_at: string | null;
  approved_by: string | null;
  sale_status: ApprovalStatus;
  sale_approved_at: string | null;
  sale_approved_by: string | null;
  payment_status: ApprovalStatus;
  payment_approved_at: string | null;
  payment_approved_by: string | null;
  entered_by: string;
  created_at: string;
};

// § Multi-line Categorized Home Expense — mirrors ShopSaleHomeExpenseLine,
// applied to Unified Sale's own settlement Home Expense field.
export type UnifiedSaleHomeExpenseLine = {
  id: string;
  category_id: string;
  employee_id: string | null;
  amount: string;
  description: string | null;
};

export type UnifiedSaleResult = UnifiedSaleBatch & {
  sales: Sale[];
  purchases: Purchase[];
  // Named to match the backend's UnifiedSaleOut.plant_payment — this is a
  // CompanyPayment (the 3-way settlement), never a customer Payment.
  plant_payment: CompanyPayment | null;
  // Legacy single-Expense field — the first Expense row, for backward
  // compat. A multi-line settlement's full picture is home_expense_lines.
  expense: Expense | null;
  owner_drawing: OwnerDrawing | null;
  home_expense_lines: UnifiedSaleHomeExpenseLine[];
};

export type PaymentReceipt = {
  id: string;
  display_id: string;
  date: string;
  customer_id: string;
  customer_name: string;
  total_credit_received: number;
  destination_type: DestinationType;
  destination_name: string;
  home_expense_amount: number;
  home_expense_category?: string;
  owner_drawings_amount: number;
  net_settlement_amount: number;
  unified_sale_id?: string;
  entered_by: string;
};
export interface CylinderTransactionCreate {
  customer_id: string;
  product_id?: string;
  qty_out: number;
  qty_in: number;
  transaction_type: string;
  notes?: string;
  entered_by: string;
}

export type CylinderType = "cross" | "pso";

export type EmptyCylinderSale = {
  id: string;
  display_id: string;
  date: string;
  customer_id: string;
  cylinder_size: "118" | "454";
  // Absent/null on sales recorded before typed tracking existed.
  cylinder_type: CylinderType | null;
  quantity: string;
  amount: string;
  notes: string | null;
  status: string;
  entered_by: string;
  created_at: string;
};

export type CylinderReturnMode = "transfer" | "cash" | "manual_add";

// Return Cylinder / Add Empty Cylinder (§ Part B/C) — one shape covering
// all 3 modes; to_customer_id only set for "transfer", payment_id only set
// for "cash" (see backend models.CylinderReturn).
export type CylinderReturn = {
  id: string;
  display_id: string;
  date: string;
  customer_id: string;
  cylinder_size: "118" | "454";
  cylinder_type: CylinderType | null;
  quantity: string;
  mode: CylinderReturnMode;
  origin: "return_cylinder" | "sell_cylinder";
  to_customer_id: string | null;
  payment_id: string | null;
  price_per_cylinder: string | null;
  total_amount: string | null;
  notes: string | null;
  status: string;
  entered_by: string;
  created_at: string;
};

export interface LedgerEntry {
  id: string;
  date: string;
  type: string;
  description: string;
  debit: number;
  credit: number;
  cyl_out: number;
  cyl_in: number;
  cash_balance: number;
  cyl_balance: number;
}

export interface CustomerCombinedLedger {
  customer_name: string;
  opening_balance: number;
  current_cash_balance: number;
  current_cyl_118: number;
  current_cyl_454: number;
  ledger: LedgerEntry[];
}

/* --- Reporting (§5, §6, §7, §8) --- */

export type ReportableTransaction = {
  id: string; type: string; date: string; display_id: string; description: string;
  amount: string | null; customer: string | null; plant: string | null;
  reference: string | null; entered_by: string; approval_info: string | null; status: string;
  // § Daily Report clean columns — structured Cylinder Type/Quantity,
  // promoted out of the free-text description (mirrors ShopTransactionRow's
  // identical fields). null for a row with no real product/quantity
  // concept (a Payment, Expense, OwnerDrawings, ...).
  cylinder_weight: string | null;
  quantity: string | null;
  unit: "cylinder" | "kg" | null;
};

export type ReportSection = {
  key: string; label: string; rows: ReportableTransaction[]; financial_total: string | null;
};

export type DailySummary = {
  total_sales: string; total_delivery_charges: string; total_purchases: string; total_customer_payments: string;
  total_plant_payments: string; total_investments: string; total_expenses: string;
  total_owner_drawings: string; net_cash_movement: string;
  total_cylinders_out: string; total_cylinders_in: string;
};

export type DailyReportData = {
  business_date: string; sections: ReportSection[]; summary: DailySummary;
};

export type WhatsAppStatus = "not_sent" | "sent" | "failed" | "unavailable";

export type GeneratedReport = {
  id: string; report_type: string; business_date: string;
  generated_at: string; generated_by: string; language: "en" | "ur";
  whatsapp_status: WhatsAppStatus; whatsapp_sent_at: string | null; whatsapp_error: string | null;
};

export type SendWhatsAppResult = { report: GeneratedReport; message: string };

// § WhatsApp Recipients & Daily Scheduler
export type WhatsAppRecipient = {
  id: string;
  phone_number: string;
  label: string | null;
  active: "active" | "inactive";
  created_at: string;
};

export type WhatsAppSendLog = {
  id: string;
  report_id: string;
  recipient_id: string;
  status: "sent" | "failed";
  sent_at: string;
  error: string | null;
  recipient_label: string | null;
  recipient_phone_number: string | null;
};

/* --- Shop Management + Board Rate --- */

export type BoardRate = {
  id: string;
  effective_date: string;
  rate_per_kg: string;
  entered_by: string;
  created_at: string;
};

export type ShopStockBatch = {
  id: string;
  customer_id: string;
  product_id: string;
  source_sale_id: string | null;
  transaction_date: string;
  quantity_received: string;
  quantity_remaining: string;
  load_rate_per_kg: string;
  source_type: "load" | "manual_add";
  notes: string | null;
  status: string;
  entered_by: string;
  created_at: string;
  product_name?: string | null;
  source_display_id?: string | null;
};

// Add Filled Cylinder Stock (§ Shop Management) — see api.shops.addStockBatch.
export type ShopStockBatchCreate = {
  date?: string;
  product_id: string;
  quantity: number;
  notes?: string;
};

// § Multi-line Categorized Home Expense — one categorized deduction line
// within a Shop Sale's settlement. Raw category_id/employee_id, resolved
// to names client-side the same way settlement_home_expense_category_id
// already is (see resolveHomeExpenseLabel in app/shops/[id]/page.tsx).
export type ShopSaleHomeExpenseLine = {
  id: string;
  category_id: string;
  employee_id: string | null;
  amount: string;
  description: string | null;
};

export type ShopSale = {
  id: string;
  display_id: string;
  date: string;
  customer_id: string;
  product_id: string;
  quantity: string;
  unit: "cylinder" | "kg";
  quantity_kg: string | null;
  supply_customer_id: string | null;
  payment_type: "cash" | "credit";
  amount_received: string | null;
  destination_account_id: string | null;
  board_rate_per_kg_used: string;
  cylinder_weight_used: string;
  saleable_kg_used: string | null;
  sale_rate_per_cylinder: string;
  total_amount: string;
  // § Segregated Profit Centers (Dashboard) — FIFO-weighted cost of goods
  // for this sale, computed server-side from the ShopStockBatch(es) it
  // drew from (see backend ShopSaleOut.cogs_amount). Only populated by
  // GET /shops/sales (the Dashboard's data source); defaults to "0" from
  // every other endpoint returning a ShopSale.
  cogs_amount: string;
  // § Manual Selling Rate override — true when sale_rate_per_cylinder was
  // typed directly rather than derived from board_rate_per_kg_used × saleable_kg_used.
  manual_rate_override: boolean;
  // § GST on Shop Sale — total_amount above stays GST-exclusive (what
  // Dashboard/P&L/Tonnage read); grand_total (= total_amount + gst_amount,
  // or equal to total_amount when GST is off) is what's actually owed/collected.
  gst_enabled: boolean;
  gst_rate: string | null;
  gst_amount: string;
  discount_enabled: boolean;
  discount_rate: string | null;
  discount_amount: string;
  grand_total: string;
  notes: string | null;
  status: string;
  entered_by: string;
  created_at: string;
  settlement_destination_type: string | null;
  settlement_target_plant_id: string | null;
  settlement_account_id: string | null;
  settlement_home_expense_description: string | null;
  settlement_home_expense_category_id: string | null;
  settlement_home_expense_employee_id: string | null;
  settlement_home_expense_amount: string | null;
  settlement_owner_drawings_amount: string | null;
  home_expense_lines: ShopSaleHomeExpenseLine[];
} & CorrectionFields;

export type ShopListRow = {
  customer: Customer;
  current_stock: string;
  today_load: string;
  today_sales: string;
  current_balance: string;
  shop_cash_balance: string;
  last_activity: string | null;
};

export type ShopProductStockSummary = {
  product_id: string;
  product_name: string;
  opening_stock: string;
  new_load: string;
  sales: string;
  closing_stock: string;
  board_rate_per_kg: string | null;
  cylinder_weight: string;
  wastage_kg: string;
  saleable_kg: string;
  sale_rate_per_cylinder: string | null;
  todays_sales_amount: string;
};

export type ShopStockSummary = {
  business_date: string;
  products: ShopProductStockSummary[];
  total_opening_stock: string;
  total_new_load: string;
  total_sales: string;
  total_closing_stock: string;
  total_sales_amount: string;
};

export type ShopTransactionRow = {
  kind: "load" | "shop_sale" | "payment" | "emergency_transfer_out" | "customer_payment";
  date: string;
  ref_id: string;
  display_id: string;
  description: string;
  quantity: string | null;
  board_rate_per_kg: string | null;
  cylinder_weight: string | null;
  sale_rate_per_cylinder: string | null;
  load_rate_per_kg: string | null;
  amount: string | null;
  // § GST visibility gap — populated only for kind=="shop_sale"; amount
  // above is already grand_total-inclusive, these break out how much of
  // it was tax.
  gst_rate: string | null;
  gst_amount: string | null;
  discount_amount?: string | null;
  // Inline Settlement (§2) — populated only for kind=="shop_sale".
  amount_received: string | null;
  amount_outstanding: string | null;
  // The named Supply Customer for "shop_sale" ("Walk-in Customer" when
  // none was picked) or "customer_payment" (always named — a Payment Only
  // collection requires one). Null for every other kind.
  customer_name: string | null;
  // Where the collected amount was routed (§ Settlement Routing) — the
  // shop-side counterpart to the plant ledger's payment-received row.
  // Null for a sale/payment with nothing collected or a pre-routing
  // change row; populated for kind in ("shop_sale", "customer_payment").
  settlement_destination_type: string | null;
  settlement_target_plant_id: string | null;
  settlement_account_id: string | null;
  settlement_home_expense_description: string | null;
  settlement_home_expense_category_id: string | null;
  settlement_home_expense_employee_id: string | null;
  settlement_home_expense_amount: string | null;
  settlement_owner_drawings_amount: string | null;
  // § Multi-line Categorized Home Expense — populated only for
  // kind=="shop_sale" when that sale used the multi-line path.
  home_expense_lines: ShopSaleHomeExpenseLine[];
  entered_by: string;
  status: string;
  correctable: boolean;
};

export type ShopSaleCorrectionRow = {
  date: string;
  ref_id: string;
  display_id: string;
  description: string;
  original_amount: string;
  correction_reason: string;
  corrected_by: string;
  corrected_at: string;
  corrected_display_id: string | null;
};

// ---------- Shop Business Finance (Engine 3) ----------

export type ShopSupplyCustomer = {
  id: string;
  shop_id: string;
  name: string;
  mobile: string | null;
  address: string | null;
  ntn?: string | null;
  gst_no?: string | null;
  cnic?: string | null;
  opening_balance: string;
  current_balance: string;
  status: string;
  entered_by: string;
  created_at: string;
};

export type ShopCustomerPayment = {
  id: string;
  display_id: string;
  date: string;
  shop_id: string;
  supply_customer_id: string;
  account_id: string | null;
  shop_sale_id: string | null;
  amount: string;
  method: string;
  notes: string | null;
  // Advance/overpayment — same convention as Payment.excess_amount: how
  // much of this payment exceeded what was owed at the time.
  excess_amount: string | null;
  // Settlement Routing (§ Payment Only mode, Record Shop Sale) — same 3-way
  // split as ShopSale/ShopCashTransfer. Null means the legacy plain
  // single-account path (account_id above) was used instead.
  settlement_destination_type: string | null;
  settlement_target_plant_id: string | null;
  settlement_account_id: string | null;
  settlement_home_expense_description: string | null;
  settlement_home_expense_category_id: string | null;
  settlement_home_expense_employee_id: string | null;
  settlement_home_expense_amount: string | null;
  settlement_owner_drawings_amount: string | null;
  status: string;
  entered_by: string;
  created_at: string;
};

export type ShopSupplyCustomerLedgerRow = {
  date: string;
  kind: "sale" | "payment";
  ref_id: string;
  display_id: string;
  description: string;
  sale_amount: string;
  payment_amount: string;
  running_balance: string;
  rate: string | null;
  entered_by: string;
  // § Supply Customer Statement — structured fields for a "sale" row,
  // null for "payment". gross_amount is the sale's true total (sale_amount
  // above is the outstanding CONTRIBUTION, a different number); board_rate_
  // per_kg is always per-KG, unlike `rate` above (unit-relative).
  gross_amount?: string | null;
  cylinder_weight?: string | null;
  quantity?: string | null;
  unit?: "cylinder" | "kg" | null;
  board_rate_per_kg?: string | null;
  // Where a Payment Only collection's money was routed (§ Payment Only) —
  // null for "sale" rows and for a "payment" row with no routing (the
  // legacy plain-account path).
  settlement_destination_type?: string | null;
  settlement_target_plant_id?: string | null;
  settlement_account_id?: string | null;
  settlement_home_expense_description?: string | null;
  settlement_home_expense_category_id?: string | null;
  settlement_home_expense_employee_id?: string | null;
  settlement_home_expense_amount?: string | null;
  settlement_owner_drawings_amount?: string | null;
  // § Shop Customer Ledger GST columns — populated only for kind=="sale".
  gst_rate?: string | null;
  gst_amount?: string | null;
  discount_amount?: string | null;
  // Sale rows only — per-line Expense breakdown; empty for payment rows / legacy sales.
  home_expense_lines?: ShopSaleHomeExpenseLine[];
};

export type ShopSupplyCustomerLedgerOut = {
  customer: ShopSupplyCustomer;
  opening_balance: string;
  total_sales: string;
  total_payments: string;
  // Cash collected at the moment of sale (full cash sales + credit sales'
  // inline-settled portion) — separate from total_payments (genuine
  // ShopCustomerPayment rows); never touched running_balance on its own.
  total_collected_at_sale: string;
  total_transactions: number;
  closing_balance: string;
  rows: ShopSupplyCustomerLedgerRow[];
};

export type ShopExpenseLine = {
  id: string;
  // Only set for line_type "expense" — an Owner Withdrawal isn't a
  // category of expense, so it carries no category_id at all.
  category_id: string | null;
  category_name: string | null;
  line_type: "expense" | "owner_withdrawal";
  amount: string;
  description: string | null;
  // § Employee Salary Tracking — set only when category is "Salary".
  employee_id?: string | null;
  employee_name?: string | null;
};

export type ShopExpenseTransaction = {
  id: string;
  display_id: string;
  date: string;
  shop_id: string;
  total_amount: string;
  account_id: string | null;
  payment_source: string | null;
  notes: string | null;
  // § Shop Expense/Withdrawal Attribution — set only when this was entered
  // alongside a known supply customer / sale (Record Shop Sale, Record
  // Supply Customer Payment); null from the standalone Record Expense form.
  supply_customer_id: string | null;
  customer_name: string | null;
  shop_sale_id: string | null;
  shop_sale_display_id: string | null;
  status: string;
  entered_by: string;
  created_at: string;
  lines: ShopExpenseLine[];
};

export type ShopCashSummary = {
  business_date: string;
  opening_cash: string;
  cash_retail_sales: string;
  supply_customer_collections: string;
  expenses: string;
  owner_withdrawals: string;
  dowa_payments: string;
  transfers_in: string;
  transfers_out: string;
  // Shop Cash Transfer (§ Shop Cash Transfer) — distinct from transfers_out
  // above (account-to-account AccountTransfer). Money pulled OUT of Shop
  // Cash via the 3-way settlement split (Home Expense / Owner Drawings /
  // Plant-or-Account).
  cash_transfers_out: string;
  // Sale/Transfer Deductions (§ Shop Cash Flow chip) — purely informational
  // totals of Home Expense / Owner Drawings bypassed via EITHER a Shop
  // Sale's or a Shop Cash Transfer's settlement routing. Never folded into
  // closing_cash — this money never touched Shop Cash to begin with.
  settlement_home_expense_total: string;
  settlement_owner_drawings_total: string;
  closing_cash: string;
};

export type ShopCashTransferCreate = {
  date?: string;
  gross_amount: number;
  home_expense_amount?: number;
  home_expense_category_id?: string;
  home_expense_description?: string;
  home_expense_employee_id?: string;
  owner_drawings_amount?: number;
  destination_type: "plant" | "account";
  target_plant_id?: string;
  account_id?: string;
  notes?: string;
  entered_by: string;
};

export type ShopCashTransfer = {
  id: string;
  display_id: string;
  date: string;
  shop_id: string;
  gross_amount: string;
  settlement_destination_type: string;
  settlement_target_plant_id: string | null;
  settlement_account_id: string | null;
  settlement_home_expense_description: string | null;
  settlement_home_expense_category_id: string | null;
  settlement_home_expense_employee_id: string | null;
  settlement_home_expense_amount: string;
  settlement_owner_drawings_amount: string;
  notes: string | null;
  status: string;
  entered_by: string;
  created_at: string;
  modified_at: string | null;
  modified_by: string | null;
};

export type ShopBusinessLedgerRow = {
  kind:
    | "cash_sale" | "credit_sale" | "customer_payment" | "expense"
    | "owner_withdrawal" | "dowa_payment" | "shop_cash_transfer";
  date: string;
  ref_id: string;
  display_id: string;
  description: string;
  amount: string;
  cash_impact: string;
  // Where the collected amount was routed (§ Settlement Routing) — the
  // shop-side counterpart to the plant ledger's payment-received row.
  // Null for a credit sale with nothing collected (all-credit) or a pre-
  // routing change row; populated for kind in ("cash_sale", "credit_sale",
  // "customer_payment", "shop_cash_transfer").
  settlement_destination_type: string | null;
  settlement_target_plant_id: string | null;
  settlement_account_id: string | null;
  settlement_home_expense_description: string | null;
  settlement_home_expense_category_id: string | null;
  settlement_home_expense_employee_id: string | null;
  settlement_home_expense_amount: string | null;
  settlement_owner_drawings_amount: string | null;
  // § GST visibility gap — populated only for kind in ("cash_sale",
  // "credit_sale"); amount above is already grand_total-inclusive.
  gst_rate: string | null;
  gst_amount: string | null;
  discount_amount?: string | null;
  // § Multi-line Categorized Home Expense — populated only for kind in
  // ("cash_sale", "credit_sale") when that ShopSale used the multi-line path.
  home_expense_lines: ShopSaleHomeExpenseLine[];
  entered_by: string;
  status: string;
};

export type ShopBusinessLedgerOut = {
  business_date: string;
  cash: ShopCashSummary;
  rows: ShopBusinessLedgerRow[];
};

export type ShopDetailOut = {
  customer: Customer;
  stock: ShopStockSummary;
  cash: ShopCashSummary;
  // The shop's own real PaymentAccount — the live, stored Shop Cash
  // balance every money movement actually posts to (§ Shop Cash Money
  // Routing). `cash.closing_cash` is the derived historical view for
  // `cash.business_date`; `account.current_balance` is the real number now.
  account: PaymentAccount;
  transactions: ShopTransactionRow[];
  corrections: CorrectionHistoryRow[];
  shop_sale_corrections: ShopSaleCorrectionRow[];
};