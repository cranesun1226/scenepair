from django.db import IntegrityError

from billing.models import LedgerAccount, LedgerEntry, LedgerTransaction


class LedgerError(Exception):
    pass


def account_for(*, advertiser, kind, enrollment=None):
    lookup = {"mode": "test", "currency": "KRW", "kind": kind}
    if kind == LedgerAccount.Kind.PG_CLEARING:
        lookup.update(advertiser=None, enrollment=None)
    elif kind == LedgerAccount.Kind.RESERVED:
        lookup.update(advertiser=advertiser, enrollment=enrollment)
    else:
        lookup.update(advertiser=advertiser, enrollment=None)
    account, _ = LedgerAccount.objects.get_or_create(**lookup)
    return LedgerAccount.objects.select_for_update().get(pk=account.pk)


def post(*, order, lot, business_key, kind, changes):
    existing = LedgerTransaction.objects.filter(business_key=business_key).first()
    expected = sorted((str(account.id), int(delta)) for account, delta in changes)
    if existing:
        actual = sorted((str(entry.account_id), entry.delta) for entry in existing.entries.all())
        if existing.order_id != order.id or existing.kind != kind or actual != expected:
            raise LedgerError("LEDGER_IDEMPOTENCY_CONFLICT")
        return existing, False
    if len(changes) < 2 or sum(delta for _, delta in changes) != 0 or any(delta == 0 for _, delta in changes):
        raise LedgerError("LEDGER_UNBALANCED")
    transaction = LedgerTransaction.objects.create(
        business_key=business_key,
        kind=kind,
        order=order,
        mode=order.mode,
        currency=order.currency,
    )
    for account, delta in changes:
        if account.mode != order.mode or account.currency != order.currency:
            raise LedgerError("LEDGER_SCOPE_MISMATCH")
        entry_lot = None if account.kind == LedgerAccount.Kind.PG_CLEARING else lot
        LedgerEntry.objects.create(transaction=transaction, account=account, lot=entry_lot, delta=delta)
        account.balance += delta
        account.version += 1
        if account.kind != LedgerAccount.Kind.PG_CLEARING and account.balance < 0:
            raise IntegrityError("사용자 원장 계정은 음수가 될 수 없습니다.")
        account.save(update_fields=["balance", "version", "updated_at"])
    return transaction, True
