from decimal import Decimal, ROUND_HALF_UP
from typing import Optional
from sqlalchemy.orm import Session
from sqlalchemy import func, Integer, cast


def next_display_id(db: Session, model, prefix: str, width: int = 4) -> str:
    """Sequential display ID: CUST-0001, SALE-000123, etc. Derives the next
    number from the highest existing numeric suffix for this prefix — never
    from row count (COUNT(*) drifts out of sync the moment any row is
    deleted, or a row is inserted through any path other than this
    function — that drift is what produced the CPAY-000025 collision this
    replaced). Casting the suffix to Integer before MAX() is required so
    'CPAY-000009' < 'CPAY-000010' compares numerically, not as strings."""
    suffix_len = len(prefix) + 1  # +1 for the hyphen
    query = db.query(func.max(cast(func.substr(model.display_id, suffix_len + 1), Integer))).filter(
        model.display_id.like(f"{prefix}-%")
    )
    # Only rows whose suffix is purely numeric take part in the MAX(). Without
    # this, a single malformed display_id (e.g. "EXP-DELTEST") makes Postgres
    # fail the whole CAST with InvalidTextRepresentation and blocks creating
    # EVERY new record of that type until the bad row is removed by hand.
    if db.get_bind().dialect.name == "postgresql":
        query = query.filter(model.display_id.op("~")(f"^{prefix}-[0-9]+$"))
    max_suffix = query.scalar()
    next_number = (max_suffix or 0) + 1
    candidate = f"{prefix}-{str(next_number).zfill(width)}"

    # Defensive: if a row with this exact display_id somehow already exists
    # (stale data, or a genuine race with another request), bump once more
    # rather than handing back a value guaranteed to collide.
    if db.query(model.id).filter(model.display_id == candidate).first():
        next_number += 1
        candidate = f"{prefix}-{str(next_number).zfill(width)}"

    return candidate


# The 3 fixed Liquidity Hub buckets Cash Management and the Payments page
# both read/write through — a customer payment routed to "office_cash", a
# Cash Management transfer, and an owner drawing all resolve to exactly one
# of these real PaymentAccount rows, so there is never a second balance.
BUCKET_ACCOUNT_LABELS = {
    "office_cash": "Office Cash",
    "owner_home": "Home Cash",
    "dowa_account": "Dowa Account",
}


def get_or_create_bucket_account(db: Session, account_type: str):
    """Returns the one real PaymentAccount row tagged with this account_type,
    creating it (zero opening balance) the first time it's needed. This is
    the single ledger row every page/router reads and writes for that
    bucket — never a value computed separately per page."""
    from app import models  # local import avoids a circular import with models.py

    label = BUCKET_ACCOUNT_LABELS.get(account_type)
    if not label:
        return None

    account = db.query(models.PaymentAccount).filter(models.PaymentAccount.account_type == account_type).first()
    if account:
        return account

    # A same-named row created before the account_type column existed —
    # tag it instead of creating a second row for the same bucket.
    account = db.query(models.PaymentAccount).filter(models.PaymentAccount.name == label).first()
    if account:
        account.account_type = account_type
        db.add(account)
        db.flush()
        return account

    account = models.PaymentAccount(
        name=label, kind="cash", account_type=account_type,
        opening_balance=0, current_balance=0, active="active",
    )
    db.add(account)
    db.flush()
    return account


def resolve_account_or_bucket(db: Session, value):
    """Resolves a settlement's account_id/account_category value to a real
    PaymentAccount row. `value` is either a real PaymentAccount UUID or one
    of the fixed bucket keys (office_cash | owner_home | dowa_account) —
    either way this returns the same row Cash Management balances come
    from, so crediting/debiting through here keeps every page in sync."""
    from uuid import UUID
    from app import models

    if not value:
        return None
    try:
        account_uuid = UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        account_uuid = None
    if account_uuid:
        return db.query(models.PaymentAccount).get(account_uuid)
    return get_or_create_bucket_account(db, str(value))


def get_or_create_shop_account(db: Session, shop):
    """Returns the ONE real PaymentAccount row that IS this shop's own Shop
    Cash (§ Shop Cash Money Routing) — same account_type/kind convention as
    the 3 Liquidity Hub buckets above, just additionally scoped by shop_id
    so multiple shops never share a balance. Deliberately keyed on BOTH
    account_type=="shop_cash" AND shop_id (never account_type alone, unlike
    get_or_create_bucket_account) — account_type=="shop_cash" is not a key
    in BUCKET_ACCOUNT_LABELS, so the generic bucket helpers above never
    resolve to a shop's account by accident."""
    from app import models  # local import avoids a circular import with models.py

    account = (
        db.query(models.PaymentAccount)
        .filter(models.PaymentAccount.account_type == "shop_cash", models.PaymentAccount.shop_id == shop.id)
        .first()
    )
    if account:
        return account

    account = models.PaymentAccount(
        name=f"Shop Cash — {shop.name}",
        kind="cash",
        account_type="shop_cash",
        shop_id=shop.id,
        opening_balance=0,
        current_balance=0,
        active="active",
    )
    db.add(account)
    db.flush()
    return account


def log_audit(db: Session, entity_type: str, entity_id, action: str, by: str, field=None, old=None, new=None, reason=None):
    """Shared AuditLog writer (§16/§31) — mirrors routers/sales.py's private
    `_log`, promoted here so Customer/Company/Shop Opening Balance
    corrections (§ Opening Balance) can share it too instead of each router
    keeping its own copy."""
    from app import models  # local import avoids a circular import with models.py

    db.add(models.AuditLog(
        entity_type=entity_type, entity_id=entity_id, action=action,
        field=field, old_value=str(old) if old is not None else None,
        new_value=str(new) if new is not None else None, performed_by=by, reason=reason,
    ))


def pending_block(what: list) -> None:
    """Delete Customer/Company/Employee guard — a write-off only ever applies
    to fully settled history, so anything still in flight blocks the delete
    and is named so the user knows exactly what to approve/cancel first.
    `what` is [(label, [display_id, ...]), ...]."""
    from fastapi import HTTPException

    parts = [
        f"{len(ids)} pending {label} ({', '.join(ids[:5])}{'…' if len(ids) > 5 else ''})"
        for label, ids in what if ids
    ]
    if parts:
        raise HTTPException(
            400,
            "Cannot delete — still has unresolved activity: " + "; ".join(parts) + ". Approve or cancel it first, then retry.",
        )


def require_live_customer(db: Session, customer_id):
    """Delete Customer — a Customer row is hard-deleted while every past
    transaction keeps pointing at its (now dangling) UUID, so any reversal/
    correction/approval that needs the live Customer row (its balance) must
    refuse cleanly instead of crashing with an AttributeError (a 500). The
    record itself is left exactly as it was — locked, not broken."""
    from fastapi import HTTPException
    from app import models  # local import avoids a circular import with models.py

    customer = db.query(models.Customer).get(customer_id) if customer_id else None
    if not customer:
        raise HTTPException(400, "Customer was deleted, so this record is locked")
    return customer


def require_live_company(db: Session, company_id):
    """Company/Plant counterpart of require_live_customer (Delete Company)."""
    from fastapi import HTTPException
    from app import models  # local import avoids a circular import with models.py

    company = db.query(models.Company).get(company_id) if company_id else None
    if not company:
        raise HTTPException(400, "Plant was deleted, so this record is locked")
    return company


def compute_gst(
    base_amount: Decimal, gst_enabled: bool, gst_rate: Optional[Decimal]
) -> tuple[bool, Optional[Decimal], Decimal, Decimal]:
    """Shared GST calc (§ GST on Sale) — gst_amount = base_amount * rate/100,
    computed fresh from whatever base_amount is passed in (the caller
    decides whether that's a frozen snapshot or a just-resynced total);
    the rate itself is never invented here, only ever the one already
    chosen by the user. Returns (enabled, rate, gst_amount, grand_total).
    `enabled` is normalized to False when no rate was actually given, so a
    stray gst_enabled=true with no rate never silently taxes at 0%."""
    enabled = bool(gst_enabled and gst_rate)
    amount = (base_amount * gst_rate / Decimal("100")) if enabled else Decimal("0")
    return enabled, (gst_rate if enabled else None), amount, base_amount + amount


_CENT = Decimal("0.01")


def compute_discount(
    base_amount: Decimal, discount_enabled: bool, discount_rate: Optional[Decimal]
) -> tuple[bool, Optional[Decimal], Decimal, Decimal]:
    """Shared Discount calc (§ Discount on Sale/Unified Sale/Shop Sale) —
    discount_amount = base_amount * rate/100, rounded to the paisa so the
    stored figures always add up exactly. Returns (enabled, rate,
    discount_amount, discounted_base). Same normalization as compute_gst:
    `enabled` is False when no rate was given, so a stray flag with no rate
    never silently discounts at 0%.

    Kept as its own helper (rather than a new parameter on compute_gst) so
    compute_gst's signature and every caller that has no discount stay
    exactly as they were — see compute_sale_totals for the discount-then-GST
    chain."""
    enabled = bool(discount_enabled and discount_rate)
    if enabled and not (Decimal("0") < discount_rate <= Decimal("100")):
        from fastapi import HTTPException
        raise HTTPException(400, "Discount rate must be greater than 0 and at most 100%")
    amount = (base_amount * discount_rate / Decimal("100")).quantize(_CENT, rounding=ROUND_HALF_UP) if enabled else Decimal("0")
    return enabled, (discount_rate if enabled else None), amount, base_amount - amount


def compute_sale_totals(
    base_amount: Decimal,
    discount_enabled: bool, discount_rate: Optional[Decimal],
    gst_enabled: bool, gst_rate: Optional[Decimal],
) -> dict:
    """Discount-then-GST chain used by every sale type that supports both:
    discounted_base = base - discount_amount; gst_amount = discounted_base *
    gst_rate/100; grand_total = discounted_base + gst_amount. base_amount
    (total_amount / total_selling_amount) is never modified — only
    grand_total reflects the discount, so Dashboard/P&L/Tonnage, which read
    the raw figure, are unaffected. With no discount this returns exactly
    what compute_gst alone would (discount_amount 0, GST on the full base)."""
    d_enabled, d_rate, d_amount, discounted_base = compute_discount(base_amount, discount_enabled, discount_rate)
    g_enabled, g_rate, g_amount, grand_total = compute_gst(discounted_base, gst_enabled, gst_rate)
    if g_enabled:
        g_amount = g_amount.quantize(_CENT, rounding=ROUND_HALF_UP)
        grand_total = discounted_base + g_amount
    return {
        "discount_enabled": d_enabled, "discount_rate": d_rate, "discount_amount": d_amount,
        "discounted_base": discounted_base,
        "gst_enabled": g_enabled, "gst_rate": g_rate, "gst_amount": g_amount,
        "grand_total": grand_total,
    }


def compute_unified_sale_totals(
    goods_amount: Decimal, delivery_charges: Decimal,
    discount_enabled: bool, discount_rate: Optional[Decimal],
    gst_enabled: bool, gst_rate: Optional[Decimal],
) -> dict:
    """Unified Sale totals where Delivery Charges are TAX-INCLUSIVE and
    flat: discount and GST run on the goods (Σ line amounts) only, then the
    delivery amount is added unchanged — 230 of delivery contributes exactly
    230 to grand_total, never 230 minus a discount plus GST. total_selling_
    amount (goods + delivery) is untouched; only grand_total differs from
    the plain discount-then-GST chain."""
    totals = compute_sale_totals(goods_amount, discount_enabled, discount_rate, gst_enabled, gst_rate)
    totals["grand_total"] = totals["grand_total"] + (delivery_charges or Decimal("0"))
    return totals


def resync_unified_sale_batch_totals(db: Session, unified_sale_id) -> None:
    """Keeps UnifiedSaleBatch.total_selling_amount/total_purchase_amount/
    total_credit_received/net_plant_payment in sync after a child Sale,
    Purchase, or Payment is corrected (routers/sales.py::correct_sale —
    including its linked-Purchase cascade — and
    routers/payments.py::correct_payment).

    These are stored (not computed-on-read) fields, set once at
    create/approve time and otherwise read only for DISPLAY — the ledger's
    "unified_sale" row (routers/ledger.py) walks total_selling_amount
    straight into its running_balance math. Without this resync, correcting
    a batch-linked Sale/Payment leaves that stored total pointing at the
    pre-correction amount forever, so every ledger row after it silently
    drifts from the customer's real current_balance even though the
    customer's own balance (updated directly by correct_sale/correct_payment)
    is correct.

    Deliberately does NOT touch net_plant_payment's downstream settlement
    effect (the plant-payable / account credit routed in
    approve_unified_sale_payment) — that money already moved, once, at
    approval; this only fixes the batch's own bookkeeping fields, never
    re-routes funds a second time."""
    from app import models  # local import avoids a circular import with models.py

    if not unified_sale_id:
        return
    batch = db.query(models.UnifiedSaleBatch).get(unified_sale_id)
    if not batch:
        return

    # total_selling_amount = Σ line amounts + delivery_charges (§ Delivery
    # Charges visibility) — same formula routers/unified_sale.py uses at
    # create/edit time (total_selling_amount = Σ item amounts +
    # delivery_charges). delivery_charges is batch-level, untouched by a
    # Sale correction, so it must be re-added here every time — omitting it
    # (as this function used to) silently zeroed the delivery charge out of
    # total_selling_amount/gst_amount/grand_total the first time any Sale
    # in the batch was ever corrected.
    total_selling_amount = (
        db.query(func.coalesce(func.sum(models.Sale.total_amount), 0))
        .filter(models.Sale.unified_sale_id == unified_sale_id, models.Sale.status == "active")
        .scalar()
    ) + (batch.delivery_charges or 0)
    # total_purchase_amount = Σ active Purchase.total_amount for the batch
    # (§ Purchase/Plant Ledger sync) — mirrors total_selling_amount above.
    # This is what posted, once, to Company.current_balance at
    # approve_unified_sale_sale (a lump sum, not per-Purchase-row) — kept
    # in sync here purely for the batch's own stored bookkeeping/display
    # (_batch_to_out), same "stored, not computed-on-read" reasoning as
    # every other field this function resyncs. Never re-posts to
    # Company.current_balance itself — that's correct_sale's linked-Purchase
    # cascade's job, exactly once, via its own reverse+repost.
    total_purchase_amount = (
        db.query(func.coalesce(func.sum(models.Purchase.total_amount), 0))
        .filter(models.Purchase.unified_sale_id == unified_sale_id, models.Purchase.status == "active")
        .scalar()
    )
    total_credit_received = (
        db.query(func.coalesce(func.sum(models.Payment.amount), 0))
        .filter(models.Payment.unified_sale_id == unified_sale_id, models.Payment.status == "active")
        .scalar()
    )
    batch.total_selling_amount = total_selling_amount
    batch.total_purchase_amount = total_purchase_amount
    batch.total_credit_received = total_credit_received
    batch.net_plant_payment = total_credit_received - (batch.home_expense_amount or 0) - (batch.owner_drawings_amount or 0)
    # GST (§ GST on Sale) — re-derives gst_amount/grand_total from the
    # freshly resynced total_selling_amount using the batch's own already-
    # frozen gst_enabled/gst_rate (never a new rate); keeps grand_total in
    # sync with total_selling_amount exactly the way this function already
    # keeps total_selling_amount itself in sync after a child correction.
    # Discount (§ Discount) — same frozen-rate re-derivation, applied first;
    # GST then runs on the discounted base (compute_sale_totals).
    # Delivery is tax-inclusive and flat (compute_unified_sale_totals): discount/GST
    # run on the goods only, so strip delivery from the base here.
    totals = compute_unified_sale_totals(
        total_selling_amount - (batch.delivery_charges or 0), batch.delivery_charges or 0,
        batch.discount_enabled, batch.discount_rate, batch.gst_enabled, batch.gst_rate,
    )
    batch.discount_amount = totals["discount_amount"]
    batch.gst_amount = totals["gst_amount"]
    batch.grand_total = totals["grand_total"]
    db.add(batch)


def adjust_cylinder_balance(db: Session, customer_id, product_id, delta):
    """Applies delta (qty_out - qty_in) to a customer's running per-product
    cylinder balance, creating the row if it doesn't exist yet. Shared by
    the cylinder-transactions router and the Sale flow, which creates its
    own linked cylinder transaction alongside every sale."""
    from app import models  # local import avoids a circular import with models.py

    row = (
        db.query(models.CustomerCylinderBalance)
        .filter(
            models.CustomerCylinderBalance.customer_id == customer_id,
            models.CustomerCylinderBalance.product_id == product_id,
        )
        .first()
    )
    if not row:
        row = models.CustomerCylinderBalance(customer_id=customer_id, product_id=product_id, balance=0)
    row.balance = row.balance + delta
    db.add(row)
    return row


def resolve_settlement_destination(db: Session, destination_type, target_plant_id, account_id, net_settlement_amount=None, shop=None):
    """Validates and normalizes settlement routing — shared by
    routers/payment_receipts.py, routers/cylinder_returns.py (§ Cylinder
    Return, cash mode), and the 3 shop-side settlement features in
    routers/shops.py (Shop Sale, Shop Cash Transfer, Shop Customer Payment —
    § Shop Cash destination). Returns (destination_type, target_plant_id,
    account_row, account_category). Raises fastapi.HTTPException on bad
    input, same as the callers did inline before this was extracted.

    net_settlement_amount, when given and <= 0 (Home Expense + Owner
    Drawings consumed the entire amount), skips the Plant/Account
    requirement entirely — apply_settlement_routing never touches either
    when net_settlement_amount isn't > 0, so requiring a pick here would
    force choosing a destination nothing actually gets routed to.

    `shop`, when given, allows account_id == "shop_cash" — routes to that
    shop's OWN PaymentAccount (get_or_create_shop_account) instead of one of
    the 3 fixed global buckets. Only the 3 shop-side callers above ever pass
    `shop`/send "shop_cash"; Payment Receipt and Cylinder Return never do,
    so this branch is simply unreachable for them under normal use — the
    guard below exists only to fail loudly rather than silently no-op
    (get_or_create_bucket_account would otherwise return None for an
    unrecognized key, per resolve_account_or_bucket) if "shop_cash" somehow
    reached here without a shop."""
    from uuid import UUID
    from fastapi import HTTPException
    from app import models  # local import avoids a circular import with models.py

    destination_type = destination_type or "plant"
    if net_settlement_amount is not None and net_settlement_amount <= 0:
        return destination_type, None, None, None
    if destination_type == "plant":
        if not target_plant_id:
            raise HTTPException(400, "target_plant_id is required when destination_type is 'plant'")
        if not db.query(models.Company).get(target_plant_id):
            raise HTTPException(404, "Target plant not found")
        return destination_type, target_plant_id, None, None

    if not account_id:
        raise HTTPException(400, "account_id is required when destination_type is 'account'")

    if account_id == "shop_cash":
        if shop is None:
            raise HTTPException(400, "account_id 'shop_cash' is only valid for shop-side settlement")
        return destination_type, None, get_or_create_shop_account(db, shop), "shop_cash"

    try:
        account_uuid = UUID(str(account_id))
    except (ValueError, TypeError, AttributeError):
        account_uuid = None
    if account_uuid:
        account_row = db.query(models.PaymentAccount).get(account_uuid)
        if not account_row:
            raise HTTPException(404, "Payment account not found")
        return destination_type, None, account_row, None

    account_row = resolve_account_or_bucket(db, account_id)
    return destination_type, None, account_row, str(account_id)


def apply_settlement_routing(
    db: Session, date, home_expense_amount, home_expense_category_id,
    owner_drawings_amount, destination_type, target_plant_id, account_row,
    net_settlement_amount, entered_by: str, source_payment_id, source_label: str,
    home_expense_description: Optional[str] = None,
    source_shop_sale_id=None,
    source_shop_cash_transfer_id=None,
    source_shop_customer_payment_id=None,
    home_expense_employee_id=None,
) -> None:
    """The money-movement side of a Payment Receipt settlement (§ Settlement
    Routing) — home_expense_amount/owner_drawings_amount bypass every Dowa
    account (auto-creates Expense/OwnerDrawings, account_id=None, same
    field-collected-cash pattern used throughout this app), and whatever's
    left (net_settlement_amount) is routed to a plant (3-way settlement —
    a CompanyPayment that reduces what Dowa owes that plant, never touching
    a Dowa account) or credited to account_row.

    Extracted from routers/payment_receipts.py so a second caller (Cylinder
    Return's "convert to cash" mode — routers/cylinder_returns.py) reuses
    the EXACT same routing rather than re-implementing it. Caller must have
    already validated destination_type/target_plant_id/account_row (see
    routers/payment_receipts.py._resolve_destination) and created the
    Payment row `source_payment_id` points at — this function only ever
    creates the bypass/settlement CHILD rows, never a Payment itself, since
    what "the payment" means differs by caller (real cash vs. a cylinder's
    deemed cash value).

    home_expense_description is optional and only used by the Shop Sale
    form's Deductions section, where a Home Expense is a free-text
    description the user typed ("fuel", "tea", ...) with no ExpenseCategory
    behind it — that path passes home_expense_category_id=None and the
    description here, which lands on Expense.description. Every other caller
    (Payment Receipt, Cylinder Return, Unified Sale) still uses the
    category-based path and leaves this None.

    source_shop_sale_id is used by Shop Sale routing so its bypass rows keep
    a valid lineage FK instead of placing a ShopSale UUID in the Payment-FK
    source_payment_id column. source_shop_cash_transfer_id is the same
    convention for Shop Cash Transfer routing, and source_shop_customer_
    payment_id for a supply customer payment's Payment Only routing."""
    from app import models  # local import avoids a circular import with models.py

    non_payment_source = source_shop_sale_id or source_shop_cash_transfer_id or source_shop_customer_payment_id

    if home_expense_amount and home_expense_amount > 0:
        db.add(models.Expense(
            display_id=next_display_id(db, models.Expense, "EXP", width=6),
            date=date, category_id=home_expense_category_id,
            amount=home_expense_amount, account_id=None, method="cash",
            description=home_expense_description or f"Auto-created from {source_label}",
            status="active", entered_by=entered_by,
            source_payment_id=None if non_payment_source else source_payment_id,
            source_shop_sale_id=source_shop_sale_id,
            source_shop_cash_transfer_id=source_shop_cash_transfer_id,
            source_shop_customer_payment_id=source_shop_customer_payment_id,
            employee_id=home_expense_employee_id,
        ))
        # Employee Salary Tracking (§ Employee Salary Tracking) — a
        # settlement-routed Home Expense tagged with the system "Salary"
        # category is a payment against that employee's balance, same as
        # any other Salary-category Expense (routers/expenses.py,
        # routers/shops.py's create_shop_expense). The caller is expected
        # to have already required home_expense_employee_id on its own
        # form when Salary was picked (see SettlementDestinationFields) —
        # this call is what actually posts the balance reduction.
        apply_salary_expense_if_needed(
            db, home_expense_category_id, home_expense_employee_id, home_expense_amount, by=entered_by,
        )

    if owner_drawings_amount and owner_drawings_amount > 0:
        db.add(models.OwnerDrawings(
            display_id=next_display_id(db, models.OwnerDrawings, "DRAW", width=6),
            date=date, amount=owner_drawings_amount, account_id=None,
            notes=f"Auto-created from {source_label}",
            status="active", entered_by=entered_by,
            source_payment_id=None if non_payment_source else source_payment_id,
            source_shop_sale_id=source_shop_sale_id,
            source_shop_cash_transfer_id=source_shop_cash_transfer_id,
            source_shop_customer_payment_id=source_shop_customer_payment_id,
        ))

    if net_settlement_amount and net_settlement_amount > 0:
        if destination_type == "plant":
            company = db.query(models.Company).get(target_plant_id)
            c_excess = net_settlement_amount - company.current_balance
            c_excess_amount = c_excess if c_excess > 0 else None
            db.add(models.CompanyPayment(
                display_id=next_display_id(db, models.CompanyPayment, "CPAY", width=6),
                date=date, company_id=target_plant_id, amount=net_settlement_amount,
                method="direct_settlement", account_id=None,
                notes=f"3-way settlement via {source_label} — customer paid plant directly",
                excess_amount=c_excess_amount, status="active",
                entered_by=entered_by, source_payment_id=source_payment_id,
                source_shop_sale_id=source_shop_sale_id,
                source_shop_cash_transfer_id=source_shop_cash_transfer_id,
                source_shop_customer_payment_id=source_shop_customer_payment_id,
            ))
            company.current_balance = company.current_balance - net_settlement_amount
            company.last_overpayment_amount = c_excess_amount
            company.last_overpayment_date = date if c_excess_amount else None
            if c_excess_amount:
                company.account_credit = company.account_credit + c_excess_amount
            db.add(company)
        elif account_row:
            account_row.current_balance = account_row.current_balance + net_settlement_amount
            db.add(account_row)
        # else: a category label with no PaymentAccount row yet (e.g.
        # "office_cash") — nothing to credit, tracked only via the caller's
        # own destination_type/account_category fields.


def reverse_payment_receipt(db: Session, payment) -> None:
    """Undoes exactly what apply_settlement_routing (+ the Payment's own
    customer-balance effect) posted for one Payment Receipt-style payment —
    shared by routers/payment_receipts.cancel_payment_receipt and Cylinder
    Return's cash-mode cancel (routers/cylinder_returns.py). Caller is
    responsible for the final payment.status/modified_at/modified_by +
    commit, same as before this was extracted."""
    from app import models  # local import avoids a circular import with models.py

    customer = require_live_customer(db, payment.customer_id)
    customer.current_balance = customer.current_balance + payment.amount
    if payment.excess_amount:
        customer.account_credit = customer.account_credit - payment.excess_amount
    db.add(customer)

    company_payment = (
        db.query(models.CompanyPayment)
        .filter(models.CompanyPayment.source_payment_id == payment.id, models.CompanyPayment.status == "active")
        .first()
    )
    if company_payment:
        company = require_live_company(db, company_payment.company_id)
        company.current_balance = company.current_balance + company_payment.amount
        if company_payment.excess_amount:
            company.account_credit = company.account_credit - company_payment.excess_amount
        db.add(company)
        company_payment.status = "cancelled"
        db.add(company_payment)
    elif payment.account_id and payment.net_settlement_amount:
        account = db.query(models.PaymentAccount).get(payment.account_id)
        if account:
            account.current_balance = account.current_balance - payment.net_settlement_amount
            db.add(account)

    # § Salary payments are never clawed back — see apply_salary_expense_
    # if_needed's docstring further below in this file. Cancelling here
    # only flips status, never touches Employee.current_balance.
    for exp in db.query(models.Expense).filter(
        models.Expense.source_payment_id == payment.id, models.Expense.status == "active"
    ).all():
        exp.status = "cancelled"
        db.add(exp)
    for draw in db.query(models.OwnerDrawings).filter(
        models.OwnerDrawings.source_payment_id == payment.id, models.OwnerDrawings.status == "active"
    ).all():
        draw.status = "cancelled"
        db.add(draw)


SALARY_CATEGORY_NAME = "Salary"


def is_salary_category(db: Session, category_id) -> bool:
    """True only for the one system-provided "Salary" ExpenseCategory (§
    Employee Salary Tracking) — never for a user-created category that
    happens to share the name (name is globally unique, so this can never
    actually collide, but the explicit is_system check documents intent)."""
    if not category_id:
        return False
    from app import models  # local import avoids a circular import with models.py
    category = db.query(models.ExpenseCategory).get(category_id)
    return bool(category and category.is_system and category.name == SALARY_CATEGORY_NAME)


def apply_salary_expense_if_needed(db: Session, category_id, employee_id, amount, by: str = "system") -> None:
    """If category_id is the system "Salary" category, requires employee_id
    and reduces that Employee's current_balance by `amount` — a Salary-
    category Expense/ShopExpenseLine is a payment against what's owed, the
    same relationship a Customer Payment has to Customer.current_balance
    (§ Employee Salary Tracking). A no-op for every other category.

    Shared by all THREE places a Salary-tagged expense can be created —
    routers/expenses.py's create_expense (main Expenses page),
    routers/shops.py's create_shop_expense (standalone Shop Expense form,
    one call per ShopExpenseLine), and apply_settlement_routing above (the
    Home Expense deduction inside Shop Sale/Shop Cash Transfer/Shop
    Customer Payment) — so the balance-reduction logic lives in exactly
    one place regardless of which of the three forms was used.

    Runs the lazy accrual catch-up first (routers/employees.py's
    _accrue_if_needed) so the balance being reduced already reflects the
    real current month's accrual, not a stale pre-rollover figure. Each
    caller is expected to have already validated "Employee is required
    when category is Salary" against its own payload before creating the
    Expense/ShopExpenseLine row — the check here is defense-in-depth, not
    the only place it's enforced.

    § Salary payments are never clawed back (deliberate, permanent design
    — confirmed, do not "fix"). This is the ONLY place in the codebase
    that ever moves Employee.current_balance for a Salary-category
    expense — there is no reversal counterpart, by design. Once a salary
    payment posts, it stays posted even if the parent transaction it rode
    in on (Shop Sale, Shop Cash Transfer, Shop Customer Payment, Unified
    Sale, or a standalone Expense) is later cancelled or corrected —
    every one of those reversal paths cancels the Expense row's `status`
    but must NEVER also add the amount back onto the employee's balance.
    This mirrors real-world payroll: once an employee has been paid, an
    unrelated transaction getting cancelled doesn't claw the salary back.
    Every OTHER settlement destination (plant settlement, Dowa account
    credit, non-Salary Home Expense categories, Owner Drawings) keeps
    reversing normally on cancel/correction — Salary is the one deliberate
    exception. See routers/shops.py::_reverse_shop_sale_settlement and
    routers/unified_sale.py::cancel_unified_sale/correct_unified_sale_
    settlement, both of which cancel the Expense row only, never touching
    Employee.current_balance."""
    if not is_salary_category(db, category_id):
        return
    from fastapi import HTTPException
    from app import models  # local import avoids a circular import with models.py
    from app.routers.employees import _accrue_if_needed  # local import avoids a circular import

    if not employee_id:
        raise HTTPException(400, "Employee is required when category is Salary")
    employee = db.query(models.Employee).get(employee_id)
    if not employee:
        raise HTTPException(404, "Employee not found")
    _accrue_if_needed(db, employee, by=by)
    employee.current_balance = employee.current_balance - amount
    db.add(employee)