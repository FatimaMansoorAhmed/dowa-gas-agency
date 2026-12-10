import uuid
from datetime import datetime

from sqlalchemy import (
    Column, String, Numeric, DateTime, ForeignKey, UniqueConstraint, Boolean, Integer,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import relationship
from sqlalchemy.types import TypeDecorator, CHAR

from app.database import Base
from app.timezone import karachi_month_str

class GUID(TypeDecorator):
    """Platform-independent UUID: Postgres UUID, or CHAR(36) on SQLite (for local dev)."""
    impl = CHAR
    cache_ok = True

    def load_dialect_impl(self, dialect):
        if dialect.name == "postgresql":
            return dialect.type_descriptor(PG_UUID())
        return dialect.type_descriptor(CHAR(36))

    def process_bind_param(self, value, dialect):
        if value is None:
            return value
        return str(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return value
        return uuid.UUID(str(value))


def gen_uuid():
    return uuid.uuid4()


class Company(Base):
    __tablename__ = "companies"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    name = Column(String, unique=True, nullable=False)
    mobile = Column(String, nullable=True)

    # Same payable pattern as Customer's receivable: opening_balance is the
    # year anchor, current_balance is the running payable, negative means
    # Dowa has paid this plant in advance (mirrors the customer advance
    # convention exactly, just on the liability side).
    opening_balance = Column(Numeric(14, 2), nullable=False, default=0)
    opening_balance_date = Column(DateTime, nullable=False, default=datetime.utcnow)
    current_balance = Column(Numeric(14, 2), nullable=False, default=0)
    opening_balance_month = Column(String, nullable=False, default=karachi_month_str)
    last_overpayment_amount = Column(Numeric(14, 2), nullable=True)
    last_overpayment_date = Column(DateTime, nullable=True)
    account_credit = Column(Numeric(14, 2), nullable=False, default=0)

    # Rate Dashboard — Remove Company (§ Rate Dashboard part b): hides this
    # company's card from the Rate Dashboard only. Does NOT deactivate the
    # company itself — it still works in Purchases, Sales, Plant Ledger,
    # Executive Dashboard, etc. Reversible via the "show on dashboard"
    # endpoint. Distinct from RateEntry rows, which stay immutable either way.
    hidden_from_rate_dashboard = Column(Boolean, nullable=False, default=False)

    parties = relationship("Party", back_populates="company", cascade="all, delete-orphan")


class Party(Base):
    __tablename__ = "parties"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_party_per_company"),)

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    company_id = Column(GUID(), ForeignKey("companies.id"), nullable=False)
    name = Column(String, nullable=False)

    company = relationship("Company", back_populates="parties")
    rates = relationship("RateEntry", back_populates="party", cascade="all, delete-orphan")


class RateEntry(Base):
    """Every rate update is its own immutable row — nothing is overwritten.
    45.4kg (commercial) is always derived from 11.8kg (domestic) at write time
    using the fixed ratio 45.4 / 11.8, never entered directly.

    party_id is nullable — some real plants have no party at all. NULL means
    "no party", not "unknown/legacy" (unlike cylinder_type's NULL
    convention elsewhere) — every reader that groups/dedups by party_id
    (routers/rates.latest_rates, the Rate Dashboard's own latestByPartyId)
    must key on (company_id, party_id) together, never party_id alone, or
    multiple no-party companies collapse into one row/slot.
    """
    __tablename__ = "rate_entries"

    RATIO = 45.4 / 11.8

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    company_id = Column(GUID(), ForeignKey("companies.id"), nullable=False)
    party_id = Column(GUID(), ForeignKey("parties.id"), nullable=True)
    rate_118 = Column(Numeric(10, 2), nullable=False)
    rate_454 = Column(Numeric(10, 2), nullable=False)
    entered_by = Column(String, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False)

    party = relationship("Party", back_populates="rates")
    company = relationship("Company")


class Customer(Base):
    __tablename__ = "customers"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # auto-generated e.g. CUST-0001
    name = Column(String, nullable=False)
    mobile = Column(String, nullable=False)
    alt_mobile = Column(String, nullable=True)
    shop_name = Column(String, nullable=True)
    address = Column(String, nullable=True)
    city_area = Column(String, nullable=True)

    # "individual" (walk-in/household customer, the original meaning of
    # this table) | "shop" (a retail outlet that receives wholesale Loads
    # via the ordinary Sale flow below and resells at the daily Board
    # Rate — see models.ShopStockBatch/ShopSale). A Shop IS a Customer row
    # rather than a separate table: it reuses every existing Sale/Payment/
    # Customer-Ledger/correction code path unchanged for the money side,
    # only the new Shop-specific tables below are genuinely new.
    customer_type = Column(String, nullable=False, default="individual")

    # Shop Business Finance (Engine 3, §19/§24) — the shop's own cash
    # position anchor, mirroring opening_balance's role for the Dowa
    # receivable side: the one hand-entered number Shop Cash is derived
    # from, never edited after (see routers/shops._compute_cash_summary).
    # Meaningless/unused for customer_type != "shop".
    shop_opening_cash = Column(Numeric(14, 2), nullable=False, default=0)

    # § Add Filled Cylinder Stock — one-time-only. Flips true the first time
    # routers/shops.py::create_manual_stock_batch succeeds for this shop
    # (onboarding: enter physical stock already on-site); every later call
    # is rejected outright, with no separate "manual correction" path — see
    # that function's docstring for the explicit scope decision this
    # enforces. Meaningless/unused for customer_type != "shop".
    initial_stock_added = Column(Boolean, nullable=False, default=False)

    # "Year Opening Balance" — the anchor for the whole ledger. Monthly
    # opening balances (see opening_balance_month below) are always derived
    # from this plus everything that happened since, never edited by hand.
    opening_balance = Column(Numeric(14, 2), nullable=False, default=0)
    opening_balance_date = Column(DateTime, nullable=False, default=datetime.utcnow)

    current_balance = Column(Numeric(14, 2), nullable=False, default=0)
    status = Column(String, nullable=False, default="active")  # active | inactive
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    last_transaction_at = Column(DateTime, nullable=True)
    opening_balance_month = Column(String, nullable=False, default=karachi_month_str)

    # Advance convention: a NEGATIVE current_balance means the customer has
    # paid ahead of what they owe. It must never be treated as a debt.
    last_overpayment_amount = Column(Numeric(14, 2), nullable=True)
    last_overpayment_date = Column(DateTime, nullable=True)

    # Account credit built up from overpayments — usable against future
    # sales (§18 Overpayment). Kept separate from current_balance so a
    # credit is always visible as its own number, not folded silently in.
    account_credit = Column(Numeric(14, 2), nullable=False, default=0)
    
    cylinder_balance_118 = Column(Numeric(10, 0), nullable=False, default=0)
    cylinder_balance_454 = Column(Numeric(10, 0), nullable=False, default=0)

    # Empty cylinders the customer currently holds and can sell back to the
    # agency — separate from cylinder_balance_118/454, which track filled
    # cylinders out on loan per size. Kept as the generic running total used
    # by the Sell Empty Cylinders flow (which doesn't split by size).
    empty_cylinders = Column(Numeric(10, 0), nullable=False, default=0)

    # Opening empty-cylinder balances, captured per size at customer
    # creation (Add New Customer form) — independent of empty_cylinders'
    # undifferentiated running total, so the 11.8kg / 45.4kg split is never
    # lost even though sales/purchases only ever move the generic total.
    empty_cylinders_118 = Column(Numeric(10, 0), nullable=False, default=0)
    empty_cylinders_454 = Column(Numeric(10, 0), nullable=False, default=0)

    # Cross / PSO breakdown WITHIN each size (§ Empty Cylinders — Size +
    # Type Model). Cross/PSO is a cylinder TYPE, never a separate size —
    # for a type-aware customer, cross + pso == the size's total above
    # (empty_cylinders_118 / _454, which stays the source of truth read
    # everywhere else: the untyped Sell Empty Cylinders flow, the ledger,
    # the dashboard). Customers created before this feature existed keep
    # their original size totals untouched here with cross/pso left at 0 —
    # that stock was never guessable into a type, so it's preserved as-is
    # and stays fully sellable via the untyped legacy path; the breakdown
    # only ever reflects transactions entered after typed tracking existed.
    empty_cylinders_118_cross = Column(Numeric(10, 0), nullable=False, default=0)
    empty_cylinders_118_pso = Column(Numeric(10, 0), nullable=False, default=0)
    empty_cylinders_454_cross = Column(Numeric(10, 0), nullable=False, default=0)
    empty_cylinders_454_pso = Column(Numeric(10, 0), nullable=False, default=0)

    # Relationships
    cylinder_transactions = relationship("CylinderTransaction", back_populates="customer", cascade="all, delete-orphan")


class Product(Base):
    """Cylinder / gas product type. Not hard-coded — administrator can add more."""
    __tablename__ = "products"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    name = Column(String, unique=True, nullable=False)  # e.g. "11.8 KG Cylinder"
    weight_kg = Column(Numeric(8, 2), nullable=False)
    active = Column(String, nullable=False, default="active")  # active | inactive


class PaymentAccount(Base):
    """A cash or bank account the agency actually holds money in."""
    __tablename__ = "payment_accounts"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    name = Column(String, unique=True, nullable=False)  # Office Cash, Home Cash, Dowa Account...
    kind = Column(String, nullable=False, default="cash")  # cash | bank
    # Tags a real PaymentAccount row as one of the fixed Liquidity Hub
    # buckets (office_cash | owner_home | dowa_account) so Cash Management
    # can find/transfer/pay against it. Null for ordinary bank/cash rows
    # that aren't one of those buckets.
    account_type = Column(String, nullable=True)
    # Shop Cash Money Routing — scopes this row to ONE shop's own account
    # ("shop_cash" account_type + this shop_id) rather than a global bucket.
    # Null for every global account (Office Cash, Home Cash, Dowa Account,
    # ...) — those stay unowned by any shop.
    # See app/utils.get_or_create_shop_account.
    shop_id = Column(GUID(), ForeignKey("customers.id"), nullable=True)
    opening_balance = Column(Numeric(14, 2), nullable=False, default=0)
    current_balance = Column(Numeric(14, 2), nullable=False, default=0)
    active = Column(String, nullable=False, default="active")

    shop = relationship("Customer", foreign_keys=[shop_id])


class AccountTransfer(Base):
    """Persisted audit-trail row for one internal money move between two
    PaymentAccount rows (Office Cash <-> Dowa Account, a shop's own Shop
    Cash <-> Office Cash, etc.) — previously /payment-accounts/transfer
    mutated both balances with no queryable history at all. Written
    atomically alongside the balance mutation in
    routers/payment_accounts.transfer_between_accounts; never corrected,
    only ever a straight record of what moved and when."""
    __tablename__ = "account_transfers"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    date = Column(DateTime, default=datetime.utcnow, nullable=False)
    from_account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=False)
    to_account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    notes = Column(String, nullable=True)
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    from_account = relationship("PaymentAccount", foreign_keys=[from_account_id])
    to_account = relationship("PaymentAccount", foreign_keys=[to_account_id])


class ExpenseCategory(Base):
    __tablename__ = "expense_categories"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    name = Column(String, unique=True, nullable=False)
    description = Column(String, nullable=True)
    active = Column(String, nullable=False, default="active")
    # System-provided category (§ Employee Salary Tracking) — currently
    # only "Salary", seeded once at startup (see migrations.py). Blocks
    # deactivate_category server-side (routers/expense_categories.py) the
    # same way Product has no delete/deactivate endpoint at all — this is
    # the one category the app itself depends on existing and staying
    # active, unlike every user-created category.
    is_system = Column(Boolean, nullable=False, default=False)


class Sale(Base):
    """One sale transaction. Rate and amount are snapshotted at write time —
    historical sales never change if today's rate changes (§6, §29)."""
    __tablename__ = "sales"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. SALE-000123
    date = Column(DateTime, nullable=False)  # business date of the sale
    # Delete Customer/Company — display snapshot, written only by the delete endpoint (NULL while the row's customer/plant is live).
    customer_label = Column(String, nullable=True)
    customer_id = Column(GUID(), ForeignKey("customers.id"), nullable=False)
    product_id = Column(GUID(), ForeignKey("products.id"), nullable=False)
    # Delete Customer/Company — display snapshot, written only by the delete endpoint (NULL while the row's customer/plant is live).
    company_label = Column(String, nullable=True)
    company_id = Column(GUID(), ForeignKey("companies.id"), nullable=True)  # plant

    quantity = Column(Numeric(10, 2), nullable=False)
    weight_per_cylinder = Column(Numeric(8, 2), nullable=False)  # snapshot from product
    total_kg = Column(Numeric(12, 2), nullable=False)
    rate_per_kg = Column(Numeric(10, 2), nullable=True)
    rate_per_cylinder = Column(Numeric(10, 2), nullable=True)
    total_amount = Column(Numeric(14, 2), nullable=False)  # stored, immutable — EXCLUDING GST; this is what Dashboard/P&L/Tonnage read, never grand_total

    # GST on Sale (optional, locked at entry) — gst_amount/grand_total are
    # computed once at creation from total_amount and the rate in effect AT
    # THAT MOMENT, then frozen forever: a later change to gst_rate here
    # (e.g. government rate change) never recomputes an existing gst_amount,
    # matching the immutable-snapshot convention already used for
    # rate_per_cylinder/total_amount. grand_total (= total_amount +
    # gst_amount, or just total_amount when GST is off) is what actually
    # posts to customer.current_balance/the ledger — GST is money owed by
    # the customer, not business revenue, so it must never be added into
    # total_amount itself.
    # § Discount (optional, locked at entry) — same convention as gst_*:
    # applied BEFORE GST (GST is computed on total - discount_amount), frozen
    # forever once saved. total_amount is never reduced by it (Dashboard/
    # P&L/Tonnage keep reading the raw figure); only grand_total reflects it.
    discount_enabled = Column(Boolean, nullable=False, default=False)
    discount_rate = Column(Numeric(5, 2), nullable=True)
    discount_amount = Column(Numeric(14, 2), nullable=False, default=0)
    gst_enabled = Column(Boolean, nullable=False, default=False)
    gst_rate = Column(Numeric(5, 2), nullable=True)
    gst_amount = Column(Numeric(14, 2), nullable=False, default=0)
    grand_total = Column(Numeric(14, 2), nullable=False)  # = total_amount + gst_amount; equals total_amount when GST is off

    gate_pass_no = Column(String, nullable=True)
    vehicle_no = Column(String, nullable=True)
    notes = Column(String, nullable=True)

    unified_sale_id = Column(GUID(), ForeignKey("unified_sale_batches.id"), nullable=True)

    # Emergency Transfer (§ Shop — Emergency Transfer) — null for every
    # ordinary sale. When set, this Sale's cylinders were drawn from THIS
    # shop's own existing FIFO stock (see EmergencyTransferBatchConsumption)
    # rather than a new plant Load — the customer is a real, non-shop
    # Customer row; company_id stays null since there's no plant-purchase
    # counterpart. Tags the row for Customer Ledger display
    # (routers/ledger.py) and drives the extra FIFO restore/re-deduct
    # branches in _apply_sale/_reverse_sale (routers/sales.py) — reusing
    # the exact same create/correct/cancel endpoints every other Sale uses,
    # not a parallel transaction type.
    emergency_transfer_shop_id = Column(GUID(), ForeignKey("customers.id"), nullable=True)

    status = Column(String, nullable=False, default="active")  # active | cancelled | reversed | corrected
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    modified_at = Column(DateTime, nullable=True)
    modified_by = Column(String, nullable=True)

    # Ledger Corrections (§1) — set on the ORIGINAL row when it is
    # superseded by a corrected replacement (status becomes "corrected",
    # never deleted). corrected_from_id is set on the NEW replacement row,
    # pointing back at the original it replaces — never the other way
    # around, so a chain of corrections reads as a simple linked list.
    corrected_by = Column(String, nullable=True)
    corrected_at = Column(DateTime, nullable=True)
    correction_reason = Column(String, nullable=True)
    corrected_from_id = Column(GUID(), nullable=True)

    # foreign_keys= required on both — two FKs to customers.id (customer_id,
    # emergency_transfer_shop_id) makes the join ambiguous otherwise.
    customer = relationship("Customer", foreign_keys=[customer_id])
    emergency_transfer_shop = relationship("Customer", foreign_keys=[emergency_transfer_shop_id])
    product = relationship("Product")
    company = relationship("Company")


class Payment(Base):
    """Money received from a customer. Strictly separate from Expense (§9, §11)."""
    __tablename__ = "payments"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. PAY-000123
    date = Column(DateTime, nullable=False)
    # Delete Customer/Company — display snapshot, written only by the delete endpoint (NULL while the row's customer/plant is live).
    customer_label = Column(String, nullable=True)
    customer_id = Column(GUID(), ForeignKey("customers.id"), nullable=False)
    sale_id = Column(GUID(), ForeignKey("sales.id"), nullable=True)  # optional allocation to one sale

    amount = Column(Numeric(14, 2), nullable=False)
    method = Column(String, nullable=False)  # cash | bank_transfer | cheque | online | other
    account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=True)
    # Shop Cash Money Routing (§3) — WHICH account the money physically came
    # FROM before landing in account_id above. Null for an ordinary
    # individual customer's payment (no tracked source, they just handed
    # over cash). Set when the payer is a shop paying down its Dowa payable
    # out of its own Shop Cash (or another chosen account) — decremented in
    # the exact same transaction that credits account_id and reduces
    # Customer.current_balance, mirroring OwnerDrawings.account_id's
    # "funding source, decremented" role.
    source_account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=True)
    reference_no = Column(String, nullable=True)
    received_by = Column(String, nullable=True)
    notes = Column(String, nullable=True)

    # Overpayment handling, mirrors the Customer advance fields at the
    # moment this specific payment was made (§18).
    excess_amount = Column(Numeric(14, 2), nullable=True)

    unified_sale_id = Column(GUID(), ForeignKey("unified_sale_batches.id"), nullable=True)

    # Payment Receipt settlement routing (§ Settlement Routing) — set only
    # by /payment-receipts, never by the plain /payments quick-pay flow.
    # "plant" -> a linked CompanyPayment (source_payment_id) does the 3-way
    # settlement; "account" -> account_id (a real PaymentAccount) or
    # account_category (a label like "office_cash" with no ledger row yet)
    # receives net_settlement_amount = amount - home_expense - drawings.
    destination_type = Column(String(50), nullable=True)
    target_plant_id = Column(GUID(), ForeignKey("companies.id"), nullable=True)
    account_category = Column(String(255), nullable=True)
    net_settlement_amount = Column(Numeric(14, 2), nullable=True)

    status = Column(String, nullable=False, default="active")  # active | cancelled | reversed | corrected
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    modified_at = Column(DateTime, nullable=True)
    modified_by = Column(String, nullable=True)

    # Ledger Corrections (§1) — see Sale.corrected_by for the convention.
    corrected_by = Column(String, nullable=True)
    corrected_at = Column(DateTime, nullable=True)
    correction_reason = Column(String, nullable=True)
    corrected_from_id = Column(GUID(), nullable=True)

    customer = relationship("Customer")
    sale = relationship("Sale")
    account = relationship("PaymentAccount", foreign_keys=[account_id])
    source_account = relationship("PaymentAccount", foreign_keys=[source_account_id])
    target_plant = relationship("Company", foreign_keys=[target_plant_id])


class Expense(Base):
    """Money the agency spends. Never touches a customer balance (§9, §11)."""
    __tablename__ = "expenses"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. EXP-000123
    date = Column(DateTime, nullable=False)
    # Nullable — a Settlement-Routing Home Expense (§ Settlement Routing) is a
    # free-text description the user typed ("fuel", "tea", ...) with no
    # ExpenseCategory behind it. Only an ordinary account-funded expense
    # (the Expenses page's own form) requires a category_id.
    category_id = Column(GUID(), ForeignKey("expense_categories.id"), nullable=True)
    amount = Column(Numeric(14, 2), nullable=False)
    # Nullable: a normal business expense is paid FROM an account (debited
    # here). An expense funded directly out of field-collected customer
    # cash (Unified Sale settlement split) never touched an account, so
    # account_id is left null and no balance is debited for it.
    account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=True)
    method = Column(String, nullable=False, default="cash")
    description = Column(String, nullable=True)
    vendor = Column(String, nullable=True)
    reference_no = Column(String, nullable=True)

    unified_sale_id = Column(GUID(), ForeignKey("unified_sale_batches.id"), nullable=True)
    # Set when this Expense was auto-created by a standalone Payment
    # Receipt's home-expense deduction — lets cancelling that receipt find
    # and reverse this row. Mirrors unified_sale_id's linkage pattern.
    source_payment_id = Column(GUID(), ForeignKey("payments.id"), nullable=True)
    source_shop_sale_id = Column(GUID(), ForeignKey("shop_sales.id"), nullable=True)
    # Set when this Expense was auto-created by a Shop Cash Transfer's Home
    # Expense deduction — mirrors source_shop_sale_id's linkage pattern.
    source_shop_cash_transfer_id = Column(GUID(), ForeignKey("shop_cash_transfers.id"), nullable=True)
    # Set when this Expense was auto-created by a supply customer payment's
    # (§ Payment Only mode) Home Expense deduction — same linkage pattern.
    source_shop_customer_payment_id = Column(GUID(), ForeignKey("shop_customer_payments.id"), nullable=True)
    # Dashboard P&L / Shop Expense integration — dual-write only, going
    # forward (no historical backfill). shop_id is the coarse display/
    # filter tag (which shop); source_shop_expense_transaction_id is the
    # precise link back to the ShopExpenseTransaction that produced this
    # row, so cancel_shop_expense (routers/shops.py) can find and reverse
    # it in the same operation — mirrors the source_payment_id pattern
    # above. Both null for every plant-level Expense.
    shop_id = Column(GUID(), ForeignKey("customers.id"), nullable=True)
    source_shop_expense_transaction_id = Column(GUID(), ForeignKey("shop_expense_transactions.id"), nullable=True)
    # Permanent snapshot set ONLY by Delete Shop (routers/shops.py's
    # delete_shop), the moment before it hard-deletes the shop_id/
    # source_shop_*_id above's targets. This row itself is never deleted or
    # reversed — the money it represents genuinely moved (Home Expense/
    # Owner Drawings/shop expense) — but its shop-side FK back-links would
    # otherwise dangle once the shop and its Sale/Transfer/Payment/
    # ExpenseTransaction are gone, so this text label (e.g. "Shop Sale
    # SHSALE-000042 (Some Shop)") is what preserves the "came from a shop"
    # context forever. Null for every row whose shop-side origin is still
    # live — read shop_id/source_shop_*_id/the live join for those.
    shop_origin_label = Column(String, nullable=True)

    # Employee Salary Tracking (§ Employee Salary Tracking) — required
    # whenever category_id is the system "Salary" category (enforced at
    # the router, not the DB, same convention as every other "required if
    # X" field in this app); null for every other category. Reduces
    # Employee.current_balance by `amount` — the same "an Expense is a
    # payment against what's owed" relationship a Customer Payment has.
    employee_id = Column(GUID(), ForeignKey("employees.id"), nullable=True)

    status = Column(String, nullable=False, default="active")
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    category = relationship("ExpenseCategory")
    account = relationship("PaymentAccount")
    shop = relationship("Customer")
    source_shop_sale = relationship("ShopSale", foreign_keys=[source_shop_sale_id])
    source_shop_cash_transfer = relationship("ShopCashTransfer", foreign_keys=[source_shop_cash_transfer_id])
    source_shop_customer_payment = relationship("ShopCustomerPayment", foreign_keys=[source_shop_customer_payment_id])


class Employee(Base):
    """An employee whose monthly salary is tracked as a running balance —
    same opening/current-balance convention as Customer's receivable/
    Company's payable, just on the "amount owed TO this person" side.
    current_balance > 0 = still owed to them (salary due); < 0 = they were
    overpaid (credit carried into next month's accrual) — never clamped to
    zero, mirroring every other advance/credit convention in this app.
    monthly_salary can change over time; past months' actual accrued
    amounts live on their own frozen EmployeeSalaryAccrual rows below,
    never recomputed from today's monthly_salary (§ Employee Salary
    Tracking)."""
    __tablename__ = "employees"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    name = Column(String, nullable=False)
    monthly_salary = Column(Numeric(14, 2), nullable=False)
    # active | inactive — an inactive employee stops accruing new salary
    # (see routers/employees.py's _accrue_if_needed) but keeps their
    # history and whatever balance they still have.
    status = Column(String, nullable=False, default="active")
    opening_balance = Column(Numeric(14, 2), nullable=False, default=0)
    opening_balance_month = Column(String, nullable=False, default=karachi_month_str)
    current_balance = Column(Numeric(14, 2), nullable=False, default=0)
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class EmployeeSalaryAccrual(Base):
    """One month's salary becoming owed — an immutable row, frozen at
    whatever Employee.monthly_salary was for that specific month (never
    recomputed if the salary later changes, same "never overwritten"
    convention as RateEntry). Created lazily — the first time anything
    reads this employee after their opening_balance_month has fallen
    behind the real current month, routers/employees.py's
    _accrue_if_needed inserts one of these per missed month (correctly
    catching up if nobody opened the Salary page for 2-3 months, not just
    detecting "the month changed once") and bumps current_balance by
    `amount` each time. Dated the 1st of its own month so it sorts
    correctly alongside Salary-category Expense rows in this employee's
    ledger."""
    __tablename__ = "employee_salary_accruals"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. SALACC-000123
    employee_id = Column(GUID(), ForeignKey("employees.id"), nullable=False)
    month = Column(String, nullable=False)  # "YYYY-MM"
    date = Column(DateTime, nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    status = Column(String, nullable=False, default="active")
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class OwnerDrawings(Base):
    """Money withdrawn by the owner for personal/household use. Tracked as
    its own ledger — must never appear as a business expense or reduce
    reported profit, only ever shown separately for cash tracking."""
    __tablename__ = "owner_drawings"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. DRAW-000123
    date = Column(DateTime, nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    # Same convention as Expense.account_id — null means funded directly
    # from field-collected cash, never deposited into an account.
    account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=True)
    notes = Column(String, nullable=True)

    unified_sale_id = Column(GUID(), ForeignKey("unified_sale_batches.id"), nullable=True)
    # Set when this OwnerDrawings row was auto-created by a standalone
    # Payment Receipt's owner-drawings deduction — mirrors unified_sale_id.
    source_payment_id = Column(GUID(), ForeignKey("payments.id"), nullable=True)
    source_shop_sale_id = Column(GUID(), ForeignKey("shop_sales.id"), nullable=True)
    # Set when this OwnerDrawings row was auto-created by a Shop Cash
    # Transfer's Owner Drawings deduction — mirrors source_shop_sale_id.
    source_shop_cash_transfer_id = Column(GUID(), ForeignKey("shop_cash_transfers.id"), nullable=True)
    # Set when this OwnerDrawings row was auto-created by a supply customer
    # payment's (§ Payment Only mode) Owner Drawings deduction.
    source_shop_customer_payment_id = Column(GUID(), ForeignKey("shop_customer_payments.id"), nullable=True)
    # Dashboard P&L / Shop Expense integration — same convention as
    # Expense.shop_id/source_shop_expense_transaction_id above.
    shop_id = Column(GUID(), ForeignKey("customers.id"), nullable=True)
    source_shop_expense_transaction_id = Column(GUID(), ForeignKey("shop_expense_transactions.id"), nullable=True)
    # Permanent snapshot set ONLY by Delete Shop — see Expense.shop_origin_
    # label's docstring for the full explanation; identical convention here.
    shop_origin_label = Column(String, nullable=True)

    status = Column(String, nullable=False, default="active")
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    account = relationship("PaymentAccount")
    shop = relationship("Customer")
    source_shop_sale = relationship("ShopSale", foreign_keys=[source_shop_sale_id])
    source_shop_cash_transfer = relationship("ShopCashTransfer", foreign_keys=[source_shop_cash_transfer_id])
    source_shop_customer_payment = relationship("ShopCustomerPayment", foreign_keys=[source_shop_customer_payment_id])


class OwnerCapital(Base):
    """Fresh capital the owner injects into the business — the reverse of
    OwnerDrawings, and deliberately kept just as separate from Sale/Payment
    accounting. Two mutually exclusive destinations, chosen at entry time:

    destination_type == "account": the full amount is credited straight to
    one PaymentAccount (account_id) — Office Cash, Home Cash, or Dowa
    Account. No Sale/Expense is created; only that one account balance moves.

    destination_type == "plant": the full amount settles a plant's payable
    directly via a linked CompanyPayment (found by
    CompanyPayment.source_owner_capital_id) — reusing the exact same
    plant-payment accounting as an ordinary CompanyPayment (excess ->
    advance/account_credit), with account_id left null so the money never
    touches Office Cash, Home Cash, or the Dowa Account.
    """
    __tablename__ = "owner_capital"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. RCAP-000123
    date = Column(DateTime, nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)

    destination_type = Column(String(50), nullable=False, default="account")  # account | plant
    account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=True)
    target_plant_id = Column(GUID(), ForeignKey("companies.id"), nullable=True)

    notes = Column(String, nullable=True)

    status = Column(String, nullable=False, default="active")  # active | cancelled
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    modified_at = Column(DateTime, nullable=True)
    modified_by = Column(String, nullable=True)

    account = relationship("PaymentAccount")
    target_plant = relationship("Company", foreign_keys=[target_plant_id])


class UnifiedSaleBatch(Base):
    """One 'Unified Sale' submission. Not itself a ledger entry — a
    lightweight grouping row so the Sale(s), Purchase(s), Payment, Expense,
    and OwnerDrawings created together in one atomic transaction can all be
    traced back to the single form submission that created them."""
    __tablename__ = "unified_sale_batches"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. USALE-000123
    date = Column(DateTime, nullable=False)
    # Delete Customer/Company — display snapshot, written only by the delete endpoint (NULL while the row's customer/plant is live).
    customer_label = Column(String, nullable=True)
    customer_id = Column(GUID(), ForeignKey("customers.id"), nullable=False)
    # Nullable — a Payment-Only batch (§ Payment-Only Pending Approval) has
    # no purchase plant at all: no items, nothing loaded, only a payment to
    # route. NULL is exactly how routers/unified_sale.py tells a Payment-
    # Only batch apart from an ordinary Full Sale (which always has one).
    # Delete Customer/Company — display snapshot, written only by the delete endpoint (NULL while the row's customer/plant is live).
    company_label = Column(String, nullable=True)
    company_id = Column(GUID(), ForeignKey("companies.id"), nullable=True)

    total_selling_amount = Column(Numeric(14, 2), nullable=False, default=0)
    total_purchase_amount = Column(Numeric(14, 2), nullable=False, default=0)
    # Optional, defaults to 0 — folded straight into total_selling_amount at
    # create/edit time (routers/unified_sale.py), so it raises what the
    # customer owes exactly like another item would, and flows into
    # net_plant_payment through total_credit_received the same way the rest
    # of the sale amount does. Never affects total_purchase_amount/COGS —
    # it is pure margin, not a cost passed through to the plant.
    delivery_charges = Column(Numeric(14, 2), nullable=False, default=0)
    total_credit_received = Column(Numeric(14, 2), nullable=False, default=0)
    # Settled money is split exactly three ways, all computed/validated
    # server-side except the two explicit ones below:
    #   home_expense_amount + owner_drawings_amount (bypass, no account touched)
    #   net_plant_payment = total_credit_received - home_expense - drawings
    # (3-way settlement straight to the plant — see CompanyPayment above).
    # Nothing from a Unified Sale settlement enters a Dowa cash/bank account.
    net_plant_payment = Column(Numeric(14, 2), nullable=False, default=0)
    home_expense_amount = Column(Numeric(14, 2), nullable=False, default=0)
    owner_drawings_amount = Column(Numeric(14, 2), nullable=False, default=0)

    # Settlement Routing (Flexible Destination) — where net_plant_payment
    # actually goes: straight to a plant's payable via a 3-way settlement
    # (target_plant_id, which may differ from company_id — the purchase
    # plant's payable always grows by total_purchase_amount regardless of
    # this), or deposited into a Dowa cash/bank account. account_id holds
    # either a real PaymentAccount UUID (as text) or a category label like
    # "cash" / "office_cash" / "owner_home" / "dowa_account" when no
    # PaymentAccount row exists yet for that bucket — never FK-enforced.
    destination_type = Column(String(50), nullable=False, default="plant")
    target_plant_id = Column(GUID(), ForeignKey("companies.id"), nullable=True)
    account_id = Column(String(255), nullable=True)

    # Optional delivery reference for the whole batch — never required to save.
    vehicle_no = Column(String, nullable=True)
    gate_pass_no = Column(String, nullable=True)
    notes = Column(String, nullable=True)

    # Legacy aggregate — kept for the Payments Register / Cash Management
    # pages, which only want batches that are FULLY posted. Derived from
    # sale_status/payment_status below (see _sync_legacy_status in
    # routers/unified_sale.py): "approved" only once BOTH sides have
    # posted, "cancelled" if either side was cancelled, else "pending".
    # Never read directly by the approval logic itself anymore.
    status = Column(String, nullable=False, default="pending")
    approved_at = Column(DateTime, nullable=True)
    approved_by = Column(String, nullable=True)

    # Sale/Load and Plant Payment/Settlement are two independent real-world
    # events (customer receives goods today, plant may be paid days later)
    # and are approved independently. sale_status gates Sale/Purchase
    # posting + the customer ledger + the purchase-plant payable increase.
    # payment_status gates the settlement routing (plant payable decrease
    # or Dowa account credit) + CompanyPayment/Expense/OwnerDrawings
    # posting. Each is pending -> approved | cancelled, and one can be
    # "approved" while the other is still "pending" — that is a valid,
    # expected state, not a bug.
    sale_status = Column(String, nullable=False, default="pending")
    sale_approved_at = Column(DateTime, nullable=True)
    sale_approved_by = Column(String, nullable=True)
    payment_status = Column(String, nullable=False, default="pending")
    payment_approved_at = Column(DateTime, nullable=True)
    payment_approved_by = Column(String, nullable=True)
    # Free-text reference for the settlement (e.g. a bank transfer/cheque
    # number) — filled in whenever it becomes available, typically right
    # before payment approval.
    payment_reference = Column(String, nullable=True)
    # Settlement Correction (§ Bug Fix — Correction Modal Routing) — set by
    # PATCH /sales/unified/{id}/correct-settlement whenever an ALREADY-
    # APPROVED settlement's destination/split is corrected. The batch's own
    # destination_type/target_plant_id/account_id/home_expense_amount/
    # owner_drawings_amount/net_plant_payment columns above are mutated in
    # place to the corrected values (there's only ever one batch — unlike
    # Sale/Payment/Purchase/CompanyPayment, correcting this never creates a
    # sibling row) — these three just record that a correction happened.
    # Null until the first correction; only ever holds the MOST RECENT
    # correction's info (the CompanyPayment/Expense/OwnerDrawings children
    # below carry the full history — old ones cancelled, never mutated).
    settlement_corrected_by = Column(String, nullable=True)
    settlement_corrected_at = Column(DateTime, nullable=True)
    settlement_correction_reason = Column(String, nullable=True)

    # GST on Sale, extended to Unified Sale (optional, locked at entry) —
    # same convention as models.Sale.gst_enabled: gst_amount/grand_total
    # computed from total_selling_amount and the rate at creation/edit
    # time, and again by utils.resync_unified_sale_batch_totals whenever a
    # child Sale correction changes total_selling_amount (using this same
    # already-frozen gst_rate — never a new rate). grand_total is what
    # approve_unified_sale_sale posts to the customer's balance/ledger;
    # total_selling_amount stays excl.-GST for anything reading it directly.
    # § Discount (optional, locked at entry) — same convention as gst_*:
    # applied BEFORE GST (GST is computed on total - discount_amount), frozen
    # forever once saved. total_amount is never reduced by it (Dashboard/
    # P&L/Tonnage keep reading the raw figure); only grand_total reflects it.
    discount_enabled = Column(Boolean, nullable=False, default=False)
    discount_rate = Column(Numeric(5, 2), nullable=True)
    discount_amount = Column(Numeric(14, 2), nullable=False, default=0)
    gst_enabled = Column(Boolean, nullable=False, default=False)
    gst_rate = Column(Numeric(5, 2), nullable=True)
    gst_amount = Column(Numeric(14, 2), nullable=False, default=0)
    grand_total = Column(Numeric(14, 2), nullable=False)  # = total_selling_amount + gst_amount

    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    customer = relationship("Customer")
    company = relationship("Company", foreign_keys=[company_id])
    target_plant = relationship("Company", foreign_keys=[target_plant_id])


class UnifiedSaleHomeExpenseLine(Base):
    """One categorized Home Expense line within a Unified Sale's settlement
    (§ Multi-line Categorized Home Expense) — mirror of
    ShopSaleHomeExpenseLine, applied to Unified Sale's own settlement Home
    Expense field the same way. Each line also has its own matching
    Expense row (account_id=None, same bypass pattern), created alongside
    it — this table is the structured/categorized record, the Expense row
    is what P&L/category totals read. Unlike ShopSaleHomeExpenseLine (whose
    parent sale posts everything atomically at creation), a Unified Sale's
    Expense rows are created "pending" and only become "active" when
    /approve-payment runs (see routers/unified_sale.py) — this row itself
    carries no status of its own, since it is descriptive metadata, not a
    balance-affecting posting. Queried directly by unified_sale_id, the
    same convention every other Unified Sale child (Sale/Purchase/
    CompanyPayment/Expense/OwnerDrawings) already uses — no ORM
    relationship on UnifiedSaleBatch itself."""
    __tablename__ = "unified_sale_home_expense_lines"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    unified_sale_id = Column(GUID(), ForeignKey("unified_sale_batches.id"), nullable=False)
    category_id = Column(GUID(), ForeignKey("expense_categories.id"), nullable=False)
    # Required whenever category is the system "Salary" category (§ Employee
    # Salary Tracking) — same convention as ShopSaleHomeExpenseLine.employee_id.
    employee_id = Column(GUID(), ForeignKey("employees.id"), nullable=True)
    amount = Column(Numeric(14, 2), nullable=False)
    description = Column(String, nullable=True)

    category = relationship("ExpenseCategory")
    employee = relationship("Employee")


class AuditLog(Base):
    """Every financial edit gets a row here — nothing is silently changed (§16, §31)."""
    __tablename__ = "audit_logs"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    entity_type = Column(String, nullable=False)  # "sale" | "payment" | "expense" | "customer"
    entity_id = Column(GUID(), nullable=False)
    action = Column(String, nullable=False)  # "create" | "update" | "cancel" | "reverse"
    field = Column(String, nullable=True)
    old_value = Column(String, nullable=True)
    new_value = Column(String, nullable=True)
    performed_by = Column(String, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow, nullable=False)
    # Opening Balance corrections (Customer/Company/Shop Cash) require a
    # reason, surfaced in the Correction History panel — earlier AuditLog
    # rows (from routers/sales.py) predate this and have none.
    reason = Column(String, nullable=True)


class Purchase(Base):
    """One purchase transaction from a plant. Mirrors Sale exactly, just
    posting to the Company payable instead of the Customer receivable."""
    __tablename__ = "purchases"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. PUR-000123
    date = Column(DateTime, nullable=False)
    # Delete Customer/Company — display snapshot, written only by the delete endpoint (NULL while the row's customer/plant is live).
    company_label = Column(String, nullable=True)
    company_id = Column(GUID(), ForeignKey("companies.id"), nullable=False)
    product_id = Column(GUID(), ForeignKey("products.id"), nullable=False)

    quantity = Column(Numeric(10, 2), nullable=False)
    weight_per_cylinder = Column(Numeric(8, 2), nullable=False)  # snapshot from product
    total_kg = Column(Numeric(12, 2), nullable=False)
    rate_per_kg = Column(Numeric(10, 2), nullable=True)
    rate_per_cylinder = Column(Numeric(10, 2), nullable=True)

    additional_charges = Column(Numeric(14, 2), nullable=False, default=0)
    transport_charges = Column(Numeric(14, 2), nullable=False, default=0)
    other_charges = Column(Numeric(14, 2), nullable=False, default=0)
    total_amount = Column(Numeric(14, 2), nullable=False)  # cylinders + all charges, stored, immutable

    gate_pass_no = Column(String, nullable=True)
    vehicle_no = Column(String, nullable=True)
    driver_name = Column(String, nullable=True)
    driver_contact = Column(String, nullable=True)
    notes = Column(String, nullable=True)

    unified_sale_id = Column(GUID(), ForeignKey("unified_sale_batches.id"), nullable=True)

    status = Column(String, nullable=False, default="active")  # active | cancelled | reversed | corrected
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    modified_at = Column(DateTime, nullable=True)
    modified_by = Column(String, nullable=True)

    # Ledger Corrections (§1) — see Sale.corrected_by for the convention.
    corrected_by = Column(String, nullable=True)
    corrected_at = Column(DateTime, nullable=True)
    correction_reason = Column(String, nullable=True)
    corrected_from_id = Column(GUID(), nullable=True)

    company = relationship("Company")
    product = relationship("Product")


class CompanyPayment(Base):
    """Money Dowa pays to a plant. Strictly separate from Expense — this
    reduces a specific plant's payable, an Expense never does."""
    __tablename__ = "company_payments"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. CPAY-000123
    date = Column(DateTime, nullable=False)
    # Delete Customer/Company — display snapshot, written only by the delete endpoint (NULL while the row's customer/plant is live).
    company_label = Column(String, nullable=True)
    company_id = Column(GUID(), ForeignKey("companies.id"), nullable=False)
    purchase_id = Column(GUID(), ForeignKey("purchases.id"), nullable=True)  # optional allocation

    amount = Column(Numeric(14, 2), nullable=False)
    method = Column(String, nullable=False)  # cash | bank_transfer | cheque | online | other | direct_settlement
    # Nullable: a normal plant payment is paid FROM a Dowa account (debited
    # here). A 3-way settlement — customer money going straight to the
    # plant via a Unified Sale, never touching a Dowa account — leaves this
    # null, mirroring Expense.account_id / OwnerDrawings.account_id.
    account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=True)
    reference_no = Column(String, nullable=True)
    paid_by = Column(String, nullable=True)
    notes = Column(String, nullable=True)

    excess_amount = Column(Numeric(14, 2), nullable=True)  # overpaid to plant -> advance/credit
    unified_sale_id = Column(GUID(), ForeignKey("unified_sale_batches.id"), nullable=True)
    # Set when this CompanyPayment was auto-created by a standalone Payment
    # Receipt's "plant" destination routing (3-way settlement) — lets
    # cancelling that receipt find and reverse this row.
    source_payment_id = Column(GUID(), ForeignKey("payments.id"), nullable=True)
    # Set when this CompanyPayment was auto-created by a Direct Plant
    # Payment Re-Investment (OwnerCapital.destination_type == "plant") —
    # mirrors source_payment_id's linkage pattern, lets cancelling that
    # Owner Capital entry find and reverse this row.
    source_owner_capital_id = Column(GUID(), ForeignKey("owner_capital.id"), nullable=True)
    # Set when this CompanyPayment was auto-created by a Shop Sale's "plant"
    # settlement routing (§ Shop Sale Settlement Routing) — lets cancelling
    # that sale find and reverse this row. Mirrors the source_shop_sale_id
    # already on Expense/OwnerDrawings for the same feature.
    source_shop_sale_id = Column(GUID(), ForeignKey("shop_sales.id"), nullable=True)
    # Set when this CompanyPayment was auto-created by a Shop Cash
    # Transfer's "plant" settlement routing — mirrors source_shop_sale_id.
    source_shop_cash_transfer_id = Column(GUID(), ForeignKey("shop_cash_transfers.id"), nullable=True)
    # Set when this CompanyPayment was auto-created by a supply customer
    # payment's (§ Payment Only mode) "plant" settlement routing.
    source_shop_customer_payment_id = Column(GUID(), ForeignKey("shop_customer_payments.id"), nullable=True)
    # Permanent snapshot set ONLY by Delete Shop — see Expense.shop_origin_
    # label's docstring for the full explanation; identical convention here.
    shop_origin_label = Column(String, nullable=True)

    status = Column(String, nullable=False, default="active")
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    modified_at = Column(DateTime, nullable=True)
    modified_by = Column(String, nullable=True)

    # Ledger Corrections (§1) — see Sale.corrected_by for the convention.
    corrected_by = Column(String, nullable=True)
    corrected_at = Column(DateTime, nullable=True)
    correction_reason = Column(String, nullable=True)
    corrected_from_id = Column(GUID(), nullable=True)

    company = relationship("Company")
    purchase = relationship("Purchase")
    account = relationship("PaymentAccount")
    source_shop_sale = relationship("ShopSale", foreign_keys=[source_shop_sale_id])
    source_shop_cash_transfer = relationship("ShopCashTransfer", foreign_keys=[source_shop_cash_transfer_id])
    source_shop_customer_payment = relationship("ShopCustomerPayment", foreign_keys=[source_shop_customer_payment_id])


class CylinderTransaction(Base):
    """Tracks physical cylinder movement (In / Out) per customer.
    Decoupled from Sales/Payments, but optionally linked to one (sale_id /
    unified_sale_id) when it was created alongside a sale.
    """
    __tablename__ = "cylinder_transactions"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. CYL-000123
    date = Column(DateTime, nullable=False, default=datetime.utcnow)

    # Delete Customer/Company — display snapshot, written only by the delete endpoint (NULL while the row's customer/plant is live).
    customer_label = Column(String, nullable=True)
    customer_id = Column(GUID(), ForeignKey("customers.id"), nullable=False)
    product_id = Column(GUID(), ForeignKey("products.id"), nullable=True)

    # Single flow linkages (optional: link to a unified sale or sale entry if created via sale)
    sale_id = Column(GUID(), ForeignKey("sales.id"), nullable=True)
    unified_sale_id = Column(GUID(), ForeignKey("unified_sale_batches.id"), nullable=True)

    # Quantities
    qty_out = Column(Numeric(10, 2), nullable=False, default=0)  # Filled cylinders delivered to customer
    qty_in = Column(Numeric(10, 2), nullable=False, default=0)   # Empty cylinders returned by customer

    # Transaction Types: 'SALE_RETURN', 'EMPTY_RECEIPT', 'EMPTY_SALE', 'ADJUSTMENT'
    transaction_type = Column(String(50), nullable=False, default="SALE_RETURN")

    notes = Column(String, nullable=True)
    status = Column(String, nullable=False, default="active")  # active | cancelled
    modified_at = Column(DateTime, nullable=True)
    modified_by = Column(String, nullable=True)

    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    customer = relationship("Customer", back_populates="cylinder_transactions")
    product = relationship("Product")
    sale = relationship("Sale")


class CustomerCylinderBalance(Base):
    """Running per-customer, per-product filled-cylinder balance — how many
    of a given product a customer currently holds (delivered minus
    returned). Kept as its own table (rather than folded into Customer)
    because a customer can carry a separate balance per product/size."""
    __tablename__ = "customer_cylinder_balances"
    __table_args__ = (UniqueConstraint("customer_id", "product_id", name="uq_cylinder_balance_per_product"),)

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    customer_id = Column(GUID(), ForeignKey("customers.id"), nullable=False)
    product_id = Column(GUID(), ForeignKey("products.id"), nullable=False)
    balance = Column(Numeric(10, 2), nullable=False, default=0)

    customer = relationship("Customer")
    product = relationship("Product")


class EmptyCylinderSale(Base):
    """One 'Sell Empty Cylinders' transaction — the agency selling a
    customer's surplus empty cylinders. Kept as its own lightweight table,
    mirroring OwnerDrawings/Expense, since a generic empty-cylinder sale has
    no fixed product/weight the way a real Sale does."""
    __tablename__ = "empty_cylinder_sales"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. ECS-000123
    date = Column(DateTime, nullable=False, default=datetime.utcnow)
    # Delete Customer/Company — display snapshot, written only by the delete endpoint (NULL while the row's customer/plant is live).
    customer_label = Column(String, nullable=True)
    customer_id = Column(GUID(), ForeignKey("customers.id"), nullable=False)

    # Which categorized balance (Customer.empty_cylinders_118 /
    # empty_cylinders_454) this sale draws down — "118" or "454".
    cylinder_size = Column(String(10), nullable=False, default="118")
    # "cross" or "pso" — which type within cylinder_size this sale draws
    # down (Customer.empty_cylinders_{size}_{type}). Nullable: sales
    # recorded before typed tracking existed have no reliable type to
    # backfill, so they're left NULL (legacy/unclassified) rather than
    # guessed; every sale recorded through the typed flow sets this.
    cylinder_type = Column(String(10), nullable=True)
    quantity = Column(Numeric(10, 0), nullable=False)
    amount = Column(Numeric(14, 2), nullable=False)
    notes = Column(String, nullable=True)

    status = Column(String, nullable=False, default="active")  # active | cancelled
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    customer = relationship("Customer")


class CylinderReturn(Base):
    """One 'Return Cylinder' action against a customer's typed empty-cylinder
    balance (Customer.empty_cylinders_{size}_{type} — same categorized
    balance EmptyCylinderSale draws down, but this covers the 3 movements
    that aren't a sale: moving cylinders to another customer's balance with
    no money involved, converting them to cash exactly like a Payment
    Receipt (see payment_id/utils.apply_settlement_routing), or a manual
    count correction/addition. mode determines which of the mode-specific
    columns below are populated:
      - "transfer": to_customer_id set, payment_id null. quantity moves
        customer_id -> to_customer_id, decrementing/incrementing the same
        empty_cylinders_{size}_{type} column on each side.
      - "cash": payment_id set (the Payment this created — same
        destination_type/target_plant_id/account routing as a Payment
        Receipt, see routers/payment_receipts.py), to_customer_id null.
        Only customer_id's balance is decremented.
      - "manual_add": neither set. Pure count increase on customer_id,
        e.g. correcting a missed entry — the counterpart to a return.

    origin distinguishes WHY a row (any mode, but only meaningful for
    "cash") was created, purely for reporting — "return_cylinder" is the
    default, ordinary Customer Ledger flow; "sell_cylinder" marks a row
    created from the standalone Empty Cylinders page's "Sell Cylinder"
    button (the retired EmptyCylinderSale flow, now just this endpoint
    with mode="cash"), so app.reporting.adapters._fetch_empty_cylinder_sales
    can keep reporting sells as their own section instead of lumping them
    into ordinary cash-mode returns."""
    __tablename__ = "cylinder_returns"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. CRET-000123
    date = Column(DateTime, nullable=False, default=datetime.utcnow)
    # Delete Customer/Company — display snapshot, written only by the delete endpoint (NULL while the row's customer/plant is live).
    customer_label = Column(String, nullable=True)
    customer_id = Column(GUID(), ForeignKey("customers.id"), nullable=False)

    # Same categorization as EmptyCylinderSale — "118"/"454" size, optional
    # "cross"/"pso" type (nullable = legacy/unclassified balance).
    cylinder_size = Column(String(10), nullable=False, default="118")
    cylinder_type = Column(String(10), nullable=True)
    quantity = Column(Numeric(10, 0), nullable=False)

    mode = Column(String(20), nullable=False)  # transfer | cash | manual_add
    origin = Column(String(20), nullable=False, default="return_cylinder")  # return_cylinder | sell_cylinder — see docstring
    # Delete Customer/Company — display snapshot, written only by the delete endpoint (NULL while the row's customer/plant is live).
    to_customer_label = Column(String, nullable=True)
    to_customer_id = Column(GUID(), ForeignKey("customers.id"), nullable=True)  # transfer only
    payment_id = Column(GUID(), ForeignKey("payments.id"), nullable=True)  # cash only; for a sell, only set when payment_received > 0

    # Sell Cylinder only (origin="sell_cylinder", mode="cash") — a real sale:
    # total_amount (= quantity * price_per_cylinder) is posted to the
    # customer's ledger as a receivable, and payment_id (if any) is the
    # optional partial/full payment against it. NULL on every legacy sell
    # row, which used the old cash-value-as-payment semantics and keeps them.
    price_per_cylinder = Column(Numeric(14, 2), nullable=True)
    total_amount = Column(Numeric(14, 2), nullable=True)

    notes = Column(String, nullable=True)
    status = Column(String, nullable=False, default="active")  # active | cancelled
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    modified_at = Column(DateTime, nullable=True)
    modified_by = Column(String, nullable=True)

    customer = relationship("Customer", foreign_keys=[customer_id])
    to_customer = relationship("Customer", foreign_keys=[to_customer_id])
    payment = relationship("Payment")


class GeneratedReport(Base):
    """One generated report file (currently only report_type == "daily") —
    metadata + where it lives on disk, so it can be listed/viewed/
    downloaded/re-sent later without re-generating it (§6, §7). Every
    (re)generation inserts a NEW row rather than overwriting an existing
    one, so a report that was already sent over WhatsApp is never silently
    replaced — the Reports page shows the full history of every run."""
    __tablename__ = "generated_reports"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    report_type = Column(String, nullable=False, default="daily")
    business_date = Column(String, nullable=False)  # "YYYY-MM-DD", Asia/Karachi business date
    file_path = Column(String, nullable=False)
    generated_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    generated_by = Column(String, nullable=False)

    # "en" or "ur" — every generation produces one row of each (§ Daily
    # Report Urdu translation), so business_date/generated_at/generated_by
    # are duplicated across a same-batch pair, distinguished only by this
    # column. WhatsApp may only ever send the "ur" row (enforced in
    # routers/reports.send_report_whatsapp) — "en" exists purely for
    # on-screen reference/download.
    language = Column(String, nullable=False, default="en")

    # WhatsApp delivery — see app/whatsapp.py. "not_sent" until a send is
    # attempted; "unavailable" means no provider credentials are configured
    # (never treated as an error — the PDF itself is unaffected).
    whatsapp_status = Column(String, nullable=False, default="not_sent")
    whatsapp_sent_at = Column(DateTime, nullable=True)
    whatsapp_error = Column(String, nullable=True)


class WhatsAppRecipient(Base):
    """A phone number allowed to request Daily Reports over WhatsApp (§
    WhatsApp Report Recipients) — add/remove list, managed on the Reports
    page. `active` lets a number be paused without losing its history
    (deleting it would orphan any WhatsAppSendLog rows pointing at it);
    the inbound webhook (app/routers/whatsapp_webhook.py) only ever
    processes messages from active rows — anyone else is silently
    ignored, since this list gates access to sensitive financial
    reports."""
    __tablename__ = "whatsapp_recipients"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    phone_number = Column(String, nullable=False)  # E.164-ish, whatever whatsapp.py's Graph API call expects
    label = Column(String, nullable=True)  # e.g. "Owner", "Accountant" — display only
    active = Column(String, nullable=False, default="active")  # active | inactive — same convention as ExpenseCategory/Product/PaymentAccount
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class WhatsAppSendLog(Base):
    """One send attempt of one GeneratedReport to one WhatsAppRecipient (§
    WhatsApp Report Recipients) — the per-recipient trail
    GeneratedReport.whatsapp_status can't provide on its own (that column
    is a single scalar per report, meaningless once there's more than one
    recipient: "sent to 3 of 4, failed for 1" has nowhere to live there).
    One row per (report, recipient) attempt; a retry inserts a NEW row
    rather than overwriting the old one, same "keep full history" rule
    GeneratedReport itself already follows.

    Since § WhatsApp Inbound Request Flow, this is also how an on-request
    send (someone messaging "reports") is audited — same table, same
    columns; there's no separate log for that path."""
    __tablename__ = "whatsapp_send_logs"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    report_id = Column(GUID(), ForeignKey("generated_reports.id"), nullable=False)
    recipient_id = Column(GUID(), ForeignKey("whatsapp_recipients.id"), nullable=False)
    status = Column(String, nullable=False)  # "sent" | "failed"
    sent_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    error = Column(String, nullable=True)

    report = relationship("GeneratedReport")
    recipient = relationship("WhatsAppRecipient")


class WhatsAppConversationState(Base):
    """In-progress "reports" conversation with one allowlisted phone number
    (§ WhatsApp Inbound Request Flow) — WhatsApp webhook deliveries are
    stateless HTTP calls with nothing tying a later reply back to an
    earlier one, so this table is what remembers "this number said
    'reports', now waiting for their date" between one inbound message
    and the next. One row per phone_number (a second "reports" message
    just overwrites/restarts it); STALE_AFTER (see
    routers/whatsapp_webhook.py) treats an old, never-finished row as if
    it were "idle" rather than resuming it, so an abandoned conversation
    from days ago can't suddenly continue."""
    __tablename__ = "whatsapp_conversation_states"

    phone_number = Column(String, primary_key=True)  # E.164, same normalize_phone_number() form as WhatsAppRecipient
    state = Column(String, nullable=False)  # "awaiting_date" | "awaiting_language"
    pending_date = Column(String, nullable=True)  # "YYYY-MM-DD" business_date, set once the date step is done
    # Set when a shortcut supplies the language BEFORE the date (e.g.
    # "reports urdu") — held here until the date step finishes, then
    # consumed the same as a normal awaiting_language reply would be.
    pending_language = Column(String, nullable=True)  # "ur" | "en"
    last_wamid = Column(String, nullable=True)  # last inbound message id processed — de-dupes Meta's at-least-once redelivery
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class BoardRate(Base):
    """The single, system-wide official daily rate/kg for shop retail
    sales — a real Pakistani LPG-trade concept, deliberately NOT per-plant
    (unlike RateEntry, which is a per-party quote never actually wired to
    Sale pricing). Immutable/append-only, same "latest as-of a date"
    resolution pattern as RateEntry (routers/rates.py) — never edited or
    deleted, only ever superseded by a newer-dated row. A ShopSale snapshots
    the resolved rate at creation time (see ShopSale below); changing the
    Board Rate later never touches any existing ShopSale."""
    __tablename__ = "board_rates"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    effective_date = Column(DateTime, nullable=False)
    rate_per_kg = Column(Numeric(10, 2), nullable=False)
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class ShopStockBatch(Base):
    """One Load's worth of physical stock sitting at a shop, preserving the
    rate it was loaded at (§8 of the Shop spec — different Loads can carry
    different rates, and that history must survive even after the stock is
    partly sold). Created automatically, in the same transaction, whenever
    an ordinary Sale posts to a customer whose customer_type is "shop" —
    see routers/sales.py's _apply_sale/_reverse_sale. There is no separate
    "enter a shop load" endpoint; a Load is always just a Sale.

    The one exception is source_type == "manual_add" (§ Add Filled Cylinder
    Stock, routers/shops.py's create_manual_stock_batch) — a batch entered
    directly against the shop with no backing Sale at all, for onboarding
    physical stock the shop already had before this system tracked it.
    source_sale_id is NULL only for these; every "load" row always has one.

    quantity_remaining is a LIVE, FIFO-mutated counter used only to decide
    which batch a ShopSale (or Emergency Transfer — see routers/sales.py's
    _consume_shop_stock_for_emergency_transfer, which draws from these same
    batches) draws from next — it is never the source for period/historical
    stock reporting (see ShopSale/reporting, which always sums the
    immutable quantity_received/ShopSale.quantity logs instead, mirroring
    how routers/ledger.py derives opening balances from summed history
    rather than a stored running field). That reporting sum MUST also
    include Emergency Transfer quantities (Sale rows with
    emergency_transfer_shop_id == this shop) alongside ShopSale.quantity —
    both draw from the same batches, so omitting either one understates
    what's actually been consumed (see _compute_stock_summary in
    routers/shops.py)."""
    __tablename__ = "shop_stock_batches"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    customer_id = Column(GUID(), ForeignKey("customers.id"), nullable=False)  # the shop
    product_id = Column(GUID(), ForeignKey("products.id"), nullable=False)
    source_sale_id = Column(GUID(), ForeignKey("sales.id"), nullable=True)  # the Load (Sale) that created this batch
    transaction_date = Column(DateTime, nullable=False)
    # 4 decimal places (not 2): a KG-based ShopSale (§15) consumes a
    # fractional cylinder-equivalent here (e.g. 10kg / 45kg saleable =
    # 0.2222) — 2dp would round that away and drift stock over repeated
    # KG sales. See routers/shops._apply_shop_sale.
    quantity_received = Column(Numeric(10, 4), nullable=False)
    quantity_remaining = Column(Numeric(10, 4), nullable=False)
    load_rate_per_kg = Column(Numeric(10, 2), nullable=False)  # historical only — NEVER used to price a ShopSale
    # "load" (the original/only case — created automatically by a Sale, see
    # above) vs "manual_add" (§ Add Filled Cylinder Stock — entered directly
    # against this shop, e.g. onboarding existing physical stock, with no
    # backing Sale/Purchase/ledger effect at all). Every pre-existing row
    # gets "load" from the column default, which is exactly what it is.
    source_type = Column(String(20), nullable=False, default="load")
    notes = Column(String, nullable=True)  # only ever set on a "manual_add" batch
    status = Column(String, nullable=False, default="active")
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    # Set only when a "manual_add" batch is cancelled (routers/shops.py's
    # cancel_manual_stock_batch) — same convention as ShopCustomerPayment/
    # ShopExpenseTransaction above. A "load" batch is never cancelled this
    # way (see that function), so these stay NULL for every one of those.
    modified_at = Column(DateTime, nullable=True)
    modified_by = Column(String, nullable=True)

    customer = relationship("Customer")
    product = relationship("Product")


class ShopSale(Base):
    """A shop's retail sale to its own end customers — a real-world event
    Dowa's ordinary Sale model doesn't represent (it's not a Dowa
    receivable; a shop's Load already paid Dowa in full via the normal
    Sale/Customer.current_balance flow). Priced from board_rate_per_kg_used
    (manually typed at sale time — see routers/shops.py::_apply_shop_sale,
    § Board Rate manual entry) — never from any ShopStockBatch.load_rate_
    per_kg, and never from any resolved system-wide BoardRate row.
    total_amount may be replaced outright by a manually typed final price
    (manual_rate_override, § Selling Price override) — sale_rate_per_
    cylinder/board_rate_per_kg_used stay board-rate-derived regardless,
    the audit trail of what the calculation would have produced. FIFO (see
    ShopSaleBatchConsumption) only ever decides which physical batch
    quantity is reduced, never the money. Every pricing field below is a
    frozen snapshot, computed once at creation and never recomputed."""
    __tablename__ = "shop_sales"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. SHSALE-000123
    date = Column(DateTime, nullable=False)
    customer_id = Column(GUID(), ForeignKey("customers.id"), nullable=False)  # the shop
    product_id = Column(GUID(), ForeignKey("products.id"), nullable=False)
    # FIFO/dashboard math (ShopStockBatch.quantity_remaining, stock summary
    # sums) is always in cylinder-equivalent units, matching ShopStockBatch —
    # see routers/shops._apply_shop_sale. `unit`/`quantity_kg` record what
    # the user actually entered without disturbing that: a unit="kg" sale
    # stores a fractional cylinder-equivalent here (quantity_kg / saleable kg
    # per cylinder) so stock math never needs two code paths.
    quantity = Column(Numeric(10, 4), nullable=False)
    unit = Column(String(10), nullable=False, default="cylinder")  # "cylinder" | "kg" — what the user entered
    quantity_kg = Column(Numeric(10, 2), nullable=True)  # actual KG sold, frozen; nullable only for rows predating this column

    # Supply Customers (§25) — null means an anonymous cash/public retail
    # sale, exactly today's behavior. "credit" always requires a
    # supply_customer_id (a credit sale to nobody is meaningless); "cash"
    # may or may not name a customer.
    # Delete Supply Customer — display snapshot, written only by the delete endpoint (NULL while the customer is live).
    supply_customer_label = Column(String, nullable=True)
    supply_customer_id = Column(GUID(), ForeignKey("shop_supply_customers.id"), nullable=True)
    payment_type = Column(String(10), nullable=False, default="cash")  # "cash" | "credit"

    # Inline Settlement (§2, Money Routing) — how much of total_amount was
    # actually collected at the point of sale, frozen forever like every
    # other pricing field here. A "cash"/walk-in sale always has
    # amount_received == total_amount (enforced server-side, never partial
    # — there's no customer to owe). A "credit" sale can be anywhere from 0
    # (today's original all-or-nothing credit behavior) up to total_amount
    # (paid in full despite being tied to a named customer) — the remainder
    # (total_amount - amount_received) is what actually posts to
    # ShopSupplyCustomer.current_balance, not the full total_amount.
    # Nullable only for rows predating this column (backfilled: cash ->
    # total_amount, credit -> 0, matching the exact behavior those rows were
    # created under before partial payment existed).
    amount_received = Column(Numeric(14, 2), nullable=True)
    # Which real PaymentAccount received amount_received — defaults to this
    # shop's own Shop Cash account, but the same account choices available
    # elsewhere (Office Cash, Dowa Account, ...) are allowed. Null only for
    # a sale with amount_received == 0 (nothing to post) or a pre-migration row.
    destination_account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=True)

    board_rate_per_kg_used = Column(Numeric(10, 2), nullable=False)
    cylinder_weight_used = Column(Numeric(8, 2), nullable=False)  # physical weight, from Product.weight_kg — informational only, NEVER used to price
    # Saleable KG actually used to price this sale = cylinder_weight_used minus
    # the fixed 0.4kg wastage (see routers/shops.FIXED_WASTAGE_KG) — frozen at
    # sale time so a later change never recomputes an old sale. Nullable: rows
    # created before this column existed have no reliable value to backfill
    # (their sale_rate_per_cylinder was computed from the full physical
    # weight, not the saleable weight) and are left NULL rather than guessed.
    saleable_kg_used = Column(Numeric(8, 2), nullable=True)
    # ALWAYS = board_rate_per_kg_used * saleable_kg_used — the audit trail
    # of what the board-rate calculation produced, never touched by the
    # Selling Price override below (§ Selling Price override).
    sale_rate_per_cylinder = Column(Numeric(10, 2), nullable=False)
    # = quantity(cylinder-equivalent) * sale_rate_per_cylinder, UNLESS
    # manual_rate_override is true — then this is whatever final amount the
    # user typed directly into the Selling Price override field, replacing
    # that calculation outright (§ Selling Price override). EXCLUDING GST
    # either way — Dashboard/P&L/Tonnage read this, never grand_total.
    total_amount = Column(Numeric(14, 2), nullable=False)
    manual_rate_override = Column(Boolean, nullable=False, default=False)

    # GST on Sale, extended to Shop Sale (optional, locked at entry — same
    # convention as models.Sale.gst_enabled/UnifiedSaleBatch.gst_enabled).
    # gst_amount/grand_total are computed from gst_rate at that moment, then
    # frozen forever — a later gst_rate change never recomputes an existing
    # row. grand_total (= total_amount + gst_amount, or just total_amount
    # when GST is off) is what actually drives amount_received bounds/
    # outstanding — see routers/shops.py::_apply_shop_sale.
    # § Discount (optional, locked at entry) — same convention as gst_*:
    # applied BEFORE GST (GST is computed on total - discount_amount), frozen
    # forever once saved. total_amount is never reduced by it (Dashboard/
    # P&L/Tonnage keep reading the raw figure); only grand_total reflects it.
    discount_enabled = Column(Boolean, nullable=False, default=False)
    discount_rate = Column(Numeric(5, 2), nullable=True)
    discount_amount = Column(Numeric(14, 2), nullable=False, default=0)
    gst_enabled = Column(Boolean, nullable=False, default=False)
    gst_rate = Column(Numeric(5, 2), nullable=True)
    gst_amount = Column(Numeric(14, 2), nullable=False, default=0)
    grand_total = Column(Numeric(14, 2), nullable=False)  # = total_amount + gst_amount; equals total_amount when GST is off

    notes = Column(String, nullable=True)
    status = Column(String, nullable=False, default="active")  # active | cancelled | corrected
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    modified_at = Column(DateTime, nullable=True)
    modified_by = Column(String, nullable=True)

    # Ledger Corrections — same convention as Sale/Payment/Purchase/CompanyPayment.
    corrected_by = Column(String, nullable=True)
    corrected_at = Column(DateTime, nullable=True)
    correction_reason = Column(String, nullable=True)
    corrected_from_id = Column(GUID(), nullable=True)

    settlement_destination_type = Column(String(50), nullable=True)
    settlement_target_plant_id = Column(GUID(), ForeignKey("companies.id"), nullable=True)
    settlement_account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=True)
    # Free-text description the user typed for the Home Expense deduction
    # (§ Settlement Routing — Shop Sale form). Only set on a settlement-
    # routed sale with a non-zero home_expense_amount; null otherwise.
    settlement_home_expense_description = Column(String, nullable=True)
    # § Home Expense category reversion — replaces free-text description
    # going forward (kept, never dropped, for historical rows created
    # while the free-text version was live). category_id lets the on-
    # screen breakdown chip resolve a name without a join, same "store
    # what's needed to render without a join" convention as
    # settlement_account_id above; employee_id is required whenever that
    # category is the system "Salary" category (§ Employee Salary
    # Tracking), reducing Employee.current_balance by the deducted amount.
    settlement_home_expense_category_id = Column(GUID(), ForeignKey("expense_categories.id"), nullable=True)
    settlement_home_expense_employee_id = Column(GUID(), ForeignKey("employees.id"), nullable=True)
    settlement_home_expense_amount = Column(Numeric(14, 2), nullable=True)
    settlement_owner_drawings_amount = Column(Numeric(14, 2), nullable=True)

    # ... other columns ...

    # 2. Define relationships AFTER columns, with explicit foreign_keys
    customer = relationship("Customer")
    product = relationship("Product")
    supply_customer = relationship("ShopSupplyCustomer")

    destination_account = relationship(
        "PaymentAccount",
        foreign_keys=[destination_account_id]
    )
    settlement_account = relationship(
        "PaymentAccount",
        foreign_keys=[settlement_account_id]
    )
    settlement_plant = relationship(
        "Company",
        foreign_keys=[settlement_target_plant_id]
    )
    home_expense_lines = relationship(
        "ShopSaleHomeExpenseLine", back_populates="shop_sale", cascade="all, delete-orphan"
    )


class ShopSaleHomeExpenseLine(Base):
    """One categorized Home Expense line within a Shop Sale's settlement
    (§ Multi-line Categorized Home Expense) — the mirror of ShopExpenseLine/
    ShopExpenseTransaction, but for the Home Expense deduction INSIDE a
    Shop Sale's settlement routing rather than a standalone expense entry.
    ShopSale.settlement_home_expense_amount/category_id/employee_id/
    description stay on the parent row read-only, for historical sales
    created before this table existed; a sale WITH rows here is a
    multi-line sale and those legacy scalar columns are left null on it.
    Each line also has its own matching Expense row (account_id=None, same
    bypass pattern every other Home Expense deduction uses), created
    alongside this one in _apply_shop_sale — this table is the structured/
    categorized record, the Expense row is what P&L/category totals read."""
    __tablename__ = "shop_sale_home_expense_lines"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    shop_sale_id = Column(GUID(), ForeignKey("shop_sales.id"), nullable=False)
    category_id = Column(GUID(), ForeignKey("expense_categories.id"), nullable=False)
    # Required whenever category is the system "Salary" category (§ Employee
    # Salary Tracking) — same convention as ShopExpenseLine.employee_id.
    employee_id = Column(GUID(), ForeignKey("employees.id"), nullable=True)
    amount = Column(Numeric(14, 2), nullable=False)
    description = Column(String, nullable=True)

    shop_sale = relationship("ShopSale", back_populates="home_expense_lines")
    category = relationship("ExpenseCategory")
    employee = relationship("Employee")


class ShopCashTransfer(Base):
    """Pushes money OUT of a shop's real Shop Cash PaymentAccount balance
    (§ Shop Cash Transfer) — not a fresh sale generating new money, an
    existing stored balance being drawn down. Always routed via the same
    3-way split as Shop Sale settlement (Home Expense / Owner Drawings /
    Plant-or-Account) — unlike ShopSale, there is no legacy single-account
    fallback, so settlement_destination_type is required, never null."""
    __tablename__ = "shop_cash_transfers"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. CASHOUT-000123
    date = Column(DateTime, nullable=False)
    shop_id = Column(GUID(), ForeignKey("customers.id"), nullable=False)

    # Total pulled from Shop Cash — validated at creation against
    # shop_account.current_balance (see routers/shops._apply_shop_cash_transfer);
    # frozen here regardless of any later balance change.
    gross_amount = Column(Numeric(14, 2), nullable=False)

    settlement_destination_type = Column(String(50), nullable=False)  # "plant" | "account"
    settlement_target_plant_id = Column(GUID(), ForeignKey("companies.id"), nullable=True)
    settlement_account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=True)
    # Free-text description the user typed for the Home Expense deduction —
    # same convention as ShopSale.settlement_home_expense_description.
    settlement_home_expense_description = Column(String, nullable=True)
    # § Home Expense category reversion — replaces free-text description
    # going forward (kept, never dropped, for historical rows created
    # while the free-text version was live). category_id lets the on-
    # screen breakdown chip resolve a name without a join, same "store
    # what's needed to render without a join" convention as
    # settlement_account_id above; employee_id is required whenever that
    # category is the system "Salary" category (§ Employee Salary
    # Tracking), reducing Employee.current_balance by the deducted amount.
    settlement_home_expense_category_id = Column(GUID(), ForeignKey("expense_categories.id"), nullable=True)
    settlement_home_expense_employee_id = Column(GUID(), ForeignKey("employees.id"), nullable=True)
    settlement_home_expense_amount = Column(Numeric(14, 2), nullable=False, default=0)
    settlement_owner_drawings_amount = Column(Numeric(14, 2), nullable=False, default=0)

    notes = Column(String, nullable=True)
    status = Column(String, nullable=False, default="active")  # active | cancelled
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    modified_at = Column(DateTime, nullable=True)
    modified_by = Column(String, nullable=True)

    shop = relationship("Customer")
    settlement_account = relationship("PaymentAccount", foreign_keys=[settlement_account_id])
    settlement_plant = relationship("Company", foreign_keys=[settlement_target_plant_id])


class ShopSaleBatchConsumption(Base):
    """Records exactly which ShopStockBatch row(s) one ShopSale drew from
    via FIFO, and how much — lets a correction/cancellation reverse the
    physical stock precisely instead of re-deriving it."""
    __tablename__ = "shop_sale_batch_consumptions"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    shop_sale_id = Column(GUID(), ForeignKey("shop_sales.id"), nullable=False)
    shop_stock_batch_id = Column(GUID(), ForeignKey("shop_stock_batches.id"), nullable=False)
    quantity_consumed = Column(Numeric(10, 4), nullable=False)  # 4dp — see ShopStockBatch.quantity_remaining


class EmergencyTransferBatchConsumption(Base):
    """Same purpose as ShopSaleBatchConsumption, mirrored for Emergency
    Transfer (§ Shop — Emergency Transfer): records exactly which
    ShopStockBatch row(s) an emergency-transfer Sale drew from via FIFO,
    and how much. Reversing (cancel or the reverse-half of a correct)
    restores quantity_remaining onto these EXACT original batches — never
    a newly created adjustment batch — so a batch's transaction_date/
    created_at (and therefore its FIFO ordering) is never disturbed by a
    correction/cancellation. A dedicated table rather than reusing
    ShopSaleBatchConsumption because that one's FK is specifically to
    shop_sales.id, not sales.id."""
    __tablename__ = "emergency_transfer_batch_consumptions"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    sale_id = Column(GUID(), ForeignKey("sales.id"), nullable=False)
    shop_stock_batch_id = Column(GUID(), ForeignKey("shop_stock_batches.id"), nullable=False)
    quantity_consumed = Column(Numeric(10, 4), nullable=False)  # 4dp — see ShopStockBatch.quantity_remaining


# ============================================================
# Shop Business Finance (Engine 3, §19-§26) — the shop's own
# cash/customer books, deliberately separate from the Dowa Customer
# Ledger/Customer.current_balance (Engine 1) and from Shop stock/FIFO
# pricing (Engine 2). Nothing here ever touches a Customer row's
# current_balance or a ShopStockBatch beyond the ShopSale linkage that
# already existed (a Supply Customer credit sale is still just a
# ShopSale — see ShopSale.supply_customer_id/payment_type above — so it
# still draws down FIFO stock and prices off the Board Rate exactly like
# any other Shop Sale; only the cash-vs-receivable destination differs).
# ============================================================

class ShopSupplyCustomer(Base):
    """A shop's own retail/wholesale customer — entirely distinct from
    models.Customer (the Dowa-side ledger). Deliberately its own table
    rather than reusing Customer: a Supply Customer has no Dowa
    receivable, no cylinder balances, no display_id sequence shared with
    Dowa customers — conflating the two would let a shop's walk-in credit
    customer accidentally show up in the Dowa Customer Ledger (§25)."""
    __tablename__ = "shop_supply_customers"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    shop_id = Column(GUID(), ForeignKey("customers.id"), nullable=False)
    name = Column(String, nullable=False)
    mobile = Column(String, nullable=True)
    address = Column(String, nullable=True)
    ntn = Column(String, nullable=True)
    gst_no = Column(String, nullable=True)
    cnic = Column(String, nullable=True)

    opening_balance = Column(Numeric(14, 2), nullable=False, default=0)
    current_balance = Column(Numeric(14, 2), nullable=False, default=0)  # receivable OWED TO the shop

    status = Column(String, nullable=False, default="active")  # active | inactive
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    shop = relationship("Customer")


class ShopCustomerPayment(Base):
    """Money a Supply Customer pays the shop, settling a credit ShopSale —
    the mirror of models.Payment, scoped to one shop's own customer book.
    Reduces ShopSupplyCustomer.current_balance, increases Shop Cash (§25)."""
    __tablename__ = "shop_customer_payments"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. SHCPAY-000123
    date = Column(DateTime, nullable=False)
    shop_id = Column(GUID(), ForeignKey("customers.id"), nullable=False)
    # Delete Supply Customer — display snapshot, written only by the delete endpoint (NULL while the customer is live).
    supply_customer_label = Column(String, nullable=True)
    supply_customer_id = Column(GUID(), ForeignKey("shop_supply_customers.id"), nullable=False)
    # Optional traceability back to the credit ShopSale this collection is
    # settling — mirrors Payment.sale_id's "optional allocation" convention
    # exactly (never required, never auto-allocated/FIFO-matched). The
    # original ShopSale's own amount_received/Balance Due stays frozen at
    # what it was when the sale was created; only
    # ShopSupplyCustomer.current_balance (the aggregate) reflects this
    # collection — see routers/shops.py's Money Routing module docstring.
    shop_sale_id = Column(GUID(), ForeignKey("shop_sales.id"), nullable=True)

    amount = Column(Numeric(14, 2), nullable=False)
    method = Column(String, nullable=False, default="cash")
    # Which real PaymentAccount received this collection — defaults to the
    # shop's own Shop Cash account, same account choices as elsewhere.
    # Only used on the LEGACY plain path (RecordSupplyCustomerPaymentModal);
    # null whenever settlement routing below is used instead, same
    # dual-path convention as ShopSale.destination_account_id.
    account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=True)
    notes = Column(String, nullable=True)

    # Advance/overpayment — same convention as Payment.excess_amount /
    # CompanyPayment.excess_amount: how much of THIS payment exceeded what
    # the supply customer actually owed at the time, snapshotted at create.
    # The balance itself going negative (never clamped to zero) is what
    # actually represents the advance; this is just the audit-trail record.
    excess_amount = Column(Numeric(14, 2), nullable=True)

    # Settlement Routing (§ Payment Only mode, Record Shop Sale) — same
    # 3-way split (Home Expense / Owner Drawings / Plant-or-Account) as
    # ShopSale/ShopCashTransfer. Optional: null means the legacy plain
    # single-account path above was used instead (see
    # routers/shops._apply_customer_payment's use_settlement_routing flag).
    settlement_destination_type = Column(String(50), nullable=True)
    settlement_target_plant_id = Column(GUID(), ForeignKey("companies.id"), nullable=True)
    settlement_account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=True)
    settlement_home_expense_description = Column(String, nullable=True)
    # § Home Expense category reversion — replaces free-text description
    # going forward (kept, never dropped, for historical rows created
    # while the free-text version was live). category_id lets the on-
    # screen breakdown chip resolve a name without a join, same "store
    # what's needed to render without a join" convention as
    # settlement_account_id above; employee_id is required whenever that
    # category is the system "Salary" category (§ Employee Salary
    # Tracking), reducing Employee.current_balance by the deducted amount.
    settlement_home_expense_category_id = Column(GUID(), ForeignKey("expense_categories.id"), nullable=True)
    settlement_home_expense_employee_id = Column(GUID(), ForeignKey("employees.id"), nullable=True)
    settlement_home_expense_amount = Column(Numeric(14, 2), nullable=True)
    settlement_owner_drawings_amount = Column(Numeric(14, 2), nullable=True)

    status = Column(String, nullable=False, default="active")  # active | cancelled
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    modified_at = Column(DateTime, nullable=True)
    modified_by = Column(String, nullable=True)

    shop = relationship("Customer")
    supply_customer = relationship("ShopSupplyCustomer")
    settlement_account = relationship("PaymentAccount", foreign_keys=[settlement_account_id])
    settlement_plant = relationship("Company", foreign_keys=[settlement_target_plant_id])
    shop_sale = relationship("ShopSale")
    account = relationship("PaymentAccount", foreign_keys=[account_id])


class ShopExpenseTransaction(Base):
    """One cash-out event at a shop, atomically grouping 1+ categorized
    ExpenseLines (§20-21) — e.g. one owner cash withdrawal split into
    Fuel/Salary/Home in a single transaction. The header carries the
    total/cash impact; each line carries its own category and
    expense-vs-owner-withdrawal classification (line_type) so reporting
    can total each category, and Owner Withdrawals separately from
    Business Expenses (§23), even when they were entered together."""
    __tablename__ = "shop_expense_transactions"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    display_id = Column(String, unique=True, nullable=False)  # e.g. SHEXP-000123
    date = Column(DateTime, nullable=False)
    shop_id = Column(GUID(), ForeignKey("customers.id"), nullable=False)

    total_amount = Column(Numeric(14, 2), nullable=False)  # = sum(lines.amount), reduces Shop Cash regardless of line_type mix
    # Which real PaymentAccount was debited — defaults to the shop's own
    # Shop Cash account (see app/utils.get_or_create_shop_account), same
    # account choices as elsewhere. payment_source stays as a free-text note
    # alongside it (e.g. "cash drawer") — kept, not restructured (§4).
    account_id = Column(GUID(), ForeignKey("payment_accounts.id"), nullable=True)
    payment_source = Column(String, nullable=True)
    notes = Column(String, nullable=True)

    # Attribution (§ Shop Expense/Withdrawal Attribution) — set only when
    # this transaction was submitted from a form that actually had this
    # context: Record Shop Sale (both), Record Supply Customer Payment
    # (supply_customer_id only). Null from the standalone Record Expense
    # form, which has neither. Header-level, not per-line — one atomic
    # transaction is entered alongside at most one sale/customer, same as
    # shop_id above.
    # Delete Supply Customer — display snapshot, written only by the delete endpoint (NULL while the customer is live).
    supply_customer_label = Column(String, nullable=True)
    supply_customer_id = Column(GUID(), ForeignKey("shop_supply_customers.id"), nullable=True)
    shop_sale_id = Column(GUID(), ForeignKey("shop_sales.id"), nullable=True)

    status = Column(String, nullable=False, default="active")  # active | cancelled
    entered_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    modified_at = Column(DateTime, nullable=True)
    modified_by = Column(String, nullable=True)

    shop = relationship("Customer")
    account = relationship("PaymentAccount")
    supply_customer = relationship("ShopSupplyCustomer")
    shop_sale = relationship("ShopSale")
    lines = relationship("ShopExpenseLine", back_populates="transaction", cascade="all, delete-orphan")


class ShopExpenseLine(Base):
    """One categorized line within a ShopExpenseTransaction (§21-22)."""
    __tablename__ = "shop_expense_lines"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    expense_transaction_id = Column(GUID(), ForeignKey("shop_expense_transactions.id"), nullable=False)
    # Nullable — a category classifies an EXPENSE (Fuel/Salary/...); an
    # owner_withdrawal isn't a category of expense at all, so this is only
    # ever set (and only ever required, see routers/shops.create_shop_expense)
    # when line_type == "expense".
    category_id = Column(GUID(), ForeignKey("expense_categories.id"), nullable=True)
    # "expense" | "owner_withdrawal" (§22-23) — Home/personal withdrawals
    # are owner_withdrawal even though entered in the same transaction as
    # genuine business expenses; both reduce Shop Cash identically, this
    # field only affects reporting classification.
    line_type = Column(String, nullable=False, default="expense")
    amount = Column(Numeric(14, 2), nullable=False)
    description = Column(String, nullable=True)
    # Employee Salary Tracking (§ Employee Salary Tracking) — required
    # whenever category_id is the system "Salary" category, same
    # convention as Expense.employee_id above. Reduces Employee.
    # current_balance by `amount`.
    employee_id = Column(GUID(), ForeignKey("employees.id"), nullable=True)

    transaction = relationship("ShopExpenseTransaction", back_populates="lines")
    category = relationship("ExpenseCategory")


# ---------- Authentication (§ Auth Module) ----------
class User(Base):
    """A real account. `role` is informational/UI only — access control is
    entirely by `status`, never by role (both roles get identical API
    access once active). See routers/auth.py, routers/users.py, deps.py."""
    __tablename__ = "users"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    name = Column(String, nullable=False)
    email = Column(String, nullable=False, unique=True)
    password_hash = Column(String, nullable=False)  # Argon2id, via argon2-cffi
    role = Column(String, nullable=False, default="staff")  # "owner" | "staff"
    status = Column(String, nullable=False, default="pending")  # pending | active | suspended | rejected
    # Reserved — no verification email is sent this phase (no mail library
    # in requirements.txt); never checked by any auth dependency. Present
    # only because the spec calls for the column; do not wire this to
    # gate access without also building the actual send-a-verification-
    # email flow first.
    email_verified = Column(Boolean, nullable=False, default=False)
    # Per-account login lockout (§ rate limiting) — reset to 0/None on
    # every successful login.
    failed_login_count = Column(Integer, nullable=False, default=0)
    locked_until = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    approved_at = Column(DateTime, nullable=True)
    approved_by = Column(GUID(), ForeignKey("users.id"), nullable=True)
    last_login_at = Column(DateTime, nullable=True)


class UserSession(Base):
    """A DB-backed session — checked live on every protected request, so a
    suspended user is blocked on their very next request, not just their
    next login (§ session mechanism). Never a JWT/stateless token."""
    __tablename__ = "user_sessions"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    user_id = Column(GUID(), ForeignKey("users.id"), nullable=False)
    # sha256 of the raw cookie token — the raw token itself only ever
    # exists in the httpOnly cookie and in-flight, never at rest, so a
    # DB-only leak (backup, read replica) can't be replayed as a live
    # session.
    token_hash = Column(String, nullable=False, unique=True, index=True)
    # Returned in the login/`/auth/me` JSON body, never as a cookie —
    # see deps.py's CSRF check.
    csrf_token = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False)  # created_at + 14 days, fixed
    revoked_at = Column(DateTime, nullable=True)
    user_agent = Column(String, nullable=True)
    ip_address = Column(String, nullable=True)


class UserAccessAudit(Base):
    """Every account state change AND every login/logout — mirrors the
    existing AuditLog convention above, kept as its own table since this
    tracks account/access events, not financial edits."""
    __tablename__ = "user_access_audit"

    id = Column(GUID(), primary_key=True, default=gen_uuid)
    # Nullable: a login_failed attempt against a nonexistent email has no
    # user to attach to — this is also exactly the case per-IP rate
    # limiting needs to catch.
    user_id = Column(GUID(), ForeignKey("users.id"), nullable=True)
    action = Column(String, nullable=False)  # register|approve|reject|suspend|reactivate|login|login_failed|logout
    performed_by = Column(GUID(), ForeignKey("users.id"), nullable=True)
    reason = Column(String, nullable=True)
    ip_address = Column(String, nullable=True)  # populated on login/login_failed rows — drives per-IP rate limiting
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
class AppSetting(Base):
    __tablename__ = "app_settings"

    key = Column(String, primary_key=True, index=True)
    value = Column(String, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)