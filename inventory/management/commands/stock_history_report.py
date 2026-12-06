"""
python manage.py stock_history_report                 -> show the report (changes nothing)
python manage.py stock_history_report --csv FILE.csv  -> also save it as a spreadsheet file
python manage.py stock_history_report --apply         -> after your approval: record the
                                                         missing opening balances
python manage.py stock_history_report --apply --products ACC001 ACC005
                                                      -> only for these product codes
"""

import csv

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from inventory.reconciliation import (
    apply_opening_balances, build_stock_report, proposed_opening_balances, tracking_started_at,
)


class Command(BaseCommand):
    help = 'Compare current stock with stock transaction history (read-only unless --apply is given).'

    def add_arguments(self, parser):
        parser.add_argument('--csv', metavar='FILE', help='Save the report as a CSV file.')
        parser.add_argument('--apply', action='store_true',
                            help='Create opening-balance Stock In records (asks for confirmation).')
        parser.add_argument('--products', nargs='+', metavar='CODE',
                            help='With --apply: only these product codes.')
        parser.add_argument('--no-input', action='store_true', help='Do not ask for confirmation.')

    def handle(self, *args, **options):
        rows = build_stock_report()
        started = tracking_started_at()
        out = self.stdout

        out.write('STOCK HISTORY REPORT  (read-only)')
        if started:
            out.write(f'Stock tracking started: {timezone.localtime(started):%d %b %Y, %I:%M %p}')
        out.write('')
        header = f"{'Code':12} {'Product':18} {'Created':12} {'Current':>8} {'In':>6} {'Out':>6} {'History':>8} {'Diff':>6}  Status"
        out.write(header)
        out.write('-' * len(header) + '-' * 20)
        for r in rows:
            out.write(
                f"{r['code']:12} {r['name'][:18]:18} {timezone.localtime(r['created_at']):%d %b %Y}  "
                f"{r['current']:>8} {r['total_in']:>6} {r['total_out']:>6} {r['calculated']:>8} "
                f"{r['difference']:>+6}  {r['status']}{' (already reconciled)' if r['opening_recorded'] else ''}"
            )
        out.write('')
        for r in rows:
            if r['difference']:
                out.write(f"- {r['code']}: {r['reason']}")

        mismatched = sum(1 for r in rows if r['difference'])
        out.write(f'\n{len(rows)} products checked, {mismatched} do not match their history.')

        if options['csv']:
            with open(options['csv'], 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                writer.writerow(['Code', 'Product', 'Created', 'Current quantity', 'Total in', 'Total out',
                                 'Calculated from history', 'Difference', 'Status', 'Explanation'])
                for r in rows:
                    writer.writerow([r['code'], r['name'], f"{timezone.localtime(r['created_at']):%Y-%m-%d %H:%M}",
                                     r['current'], r['total_in'], r['total_out'], r['calculated'],
                                     r['difference'], r['status'], r['reason']])
            out.write(f"Report saved to {options['csv']}")

        proposals = proposed_opening_balances(rows, options['products'])
        if options['products']:
            known = {r['code'].upper() for r in rows}
            unknown = [c for c in options['products'] if c.upper() not in known]
            if unknown:
                raise CommandError(f"Unknown product code(s): {', '.join(unknown)}")

        if not options['apply']:
            if proposals:
                out.write('\nProposed fix (NOT applied): add one "Stock In" opening-balance record for:')
                for r in proposals:
                    out.write(f"  {r['code']}: +{r['difference']}")
                out.write('Product quantities would NOT change. To apply after approval, run with --apply.')
            return

        if not proposals:
            out.write('\nNothing to apply.')
            return

        out.write('\nThis will ADD these Stock In records (product quantities stay the same):')
        for r in proposals:
            out.write(f"  {r['code']}: +{r['difference']}  ({r['current']} in stock, history explains {r['calculated']})")
        if not options['no_input']:
            if input('Type YES to continue: ').strip() != 'YES':
                out.write('Cancelled. Nothing was changed.')
                return

        created = apply_opening_balances(options['products'])
        out.write(self.style.SUCCESS(f'Created {len(created)} opening-balance record(s).'))
