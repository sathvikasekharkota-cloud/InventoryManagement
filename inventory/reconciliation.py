"""
Stock history check: compares each product's current quantity with
what its stock transactions add up to.

    calculated from history = total Stock In - total Stock Out
    difference              = current quantity - calculated from history

A positive difference usually means the product already had stock before
stock tracking started (or stock was changed directly, without a
transaction). Nothing here changes product quantities.
"""

from django.db import transaction
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce

from products.models import Product
from .models import StockTransaction

OPENING_NOTE = 'Opening balance (stock history reconciliation)'


def tracking_started_at():
    """When the stock transaction table was created (from Django's migration records)."""
    from django.db.migrations.recorder import MigrationRecorder
    record = MigrationRecorder.Migration.objects.filter(app='inventory', name='0001_initial').first()
    return record.applied if record else None


def build_stock_report():
    started = tracking_started_at()
    products = Product.objects.annotate(
        total_in=Coalesce(Sum('stock_transactions__quantity', filter=Q(stock_transactions__transaction_type='IN')), 0),
        total_out=Coalesce(Sum('stock_transactions__quantity', filter=Q(stock_transactions__transaction_type='OUT')), 0),
    ).order_by('id')

    opening_done = set(
        StockTransaction.objects.filter(note=OPENING_NOTE).values_list('product_id', flat=True)
    )

    rows = []
    for product in products:
        calculated = product.total_in - product.total_out
        difference = product.quantity - calculated
        created_before = bool(started and product.created_at < started)

        if difference == 0:
            status, reason = 'OK', 'History matches current stock.'
        elif difference > 0 and created_before:
            status = 'MISSING OPENING BALANCE'
            reason = (f'Product was created before stock tracking started; its starting stock '
                      f'({difference}) was never recorded as a transaction.')
        elif difference > 0:
            status = 'UNRECORDED INCREASE'
            reason = 'Stock is higher than its history explains (changed without a Stock In record).'
        else:
            status = 'NEEDS STOCK COUNT'
            reason = ('History shows more stock than the product has. Some stock left without a '
                      'Stock Out record. Count the real stock before fixing.')

        rows.append({
            'product': product,
            'code': product.product_code,
            'name': product.product_name,
            'created_at': product.created_at,
            'current': product.quantity,
            'total_in': product.total_in,
            'total_out': product.total_out,
            'calculated': calculated,
            'difference': difference,
            'created_before_tracking': created_before,
            'status': status,
            'reason': reason,
            'opening_recorded': product.id in opening_done,
        })
    return rows


def proposed_opening_balances(rows, codes=None):
    """Only products whose stock is higher than their history, and that
    have not been reconciled before, get an opening-balance record."""
    wanted = {c.upper() for c in codes} if codes else None
    return [
        r for r in rows
        if r['difference'] > 0 and not r['opening_recorded']
        and (wanted is None or r['code'].upper() in wanted)
    ]


def apply_opening_balances(codes=None):
    """Create one 'Stock In' record per product for its missing opening stock.

    Product quantities are NOT changed: the record only explains stock the
    product already has. Runs in one database transaction and recalculates
    everything inside it, so the numbers cannot change half-way.
    """
    with transaction.atomic():
        list(Product.objects.select_for_update().order_by('id'))
        created = []
        for row in proposed_opening_balances(build_stock_report(), codes):
            created.append(StockTransaction.objects.create(
                product=row['product'],
                transaction_type=StockTransaction.TransactionType.STOCK_IN,
                quantity=row['difference'],
                note=OPENING_NOTE,
            ))
        return created
