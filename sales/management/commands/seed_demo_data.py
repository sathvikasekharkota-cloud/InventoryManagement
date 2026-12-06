"""
Adds realistic DEMO products, stock deliveries and sales to a TEST database.

    $env:DJANGO_DB_PATH = "db_demo.sqlite3"
    python manage.py seed_demo_data --check-only   # only show which database would be used
    python manage.py seed_demo_data                # add the demo data

Safety
------
* Refuses to run on the original db.sqlite3 (unless --allow-original-database
  is given AND "IMPORT DEMO DATA" is typed), on a file inside backups/,
  or when DJANGO_DB_PATH is not set. The database file must already exist
  (copy db.sqlite3 first), so a new empty database is never created by mistake.
* Never deletes or edits existing products, users, sales or transactions.
* Safe to run many times: products are matched by code, sales by a fixed
  submission token, deliveries by their note. Existing ones are skipped.

How demo records are marked
---------------------------
* Products:  product code starts with "DEMO-"
* Sales:     note starts with "Demo data"; fixed submission tokens
* Deliveries: note ends with "[demo]"
* Users:     demo_cashier and demo_manager (first name "Demo"); they have
             no usable password, so nobody can log in as them.

Stock always stays consistent: products start with an "Opening stock"
Stock In record (like the Add Product page), sales go through the normal
create_sale() / cancel_sale() code, which writes the Stock Out / Stock In
records. Afterwards the dates are moved back so the history is spread
over the last six weeks.
"""

import os
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from accounts.roles import ADMIN, STAFF, assign_role
from inventory.models import StockTransaction
from products.models import Product
from sales.models import Sale
from sales.services import cancel_sale, create_sale

DEMO_PREFIX = 'DEMO-'
DEMO_NOTE = 'Demo data'
TOKEN_NAMESPACE = uuid.UUID('6f1c1d2e-8a51-4c1e-9a43-5d7f0e2b9c10')
OPENING_NOTE = 'Opening stock (entered when the product was added)'

# code, name, category, price, opening stock, description
PRODUCTS = [
    ('DEMO-EL-001', 'Sony WH-1000XM5 Wireless Headphones', 'Electronics', '29990.00', 12,
     'Noise-cancelling over-ear headphones, 30-hour battery, black.'),
    ('DEMO-EL-002', 'JBL Flip 6 Bluetooth Speaker', 'Electronics', '9999.00', 20,
     'Portable waterproof (IP67) speaker, 12-hour playtime, blue.'),
    ('DEMO-EL-003', 'Samsung 32" Smart Monitor M5', 'Electronics', '22499.00', 8,
     '32-inch Full HD smart monitor with built-in streaming apps.'),
    ('DEMO-EL-004', 'Philips LED Desk Lamp', 'Electronics', '1899.00', 30,
     'Rechargeable LED study lamp with 3 brightness levels.'),
    ('DEMO-CA-001', 'Logitech MX Master 3S Mouse', 'Computer Accessories', '9495.00', 18,
     'Wireless ergonomic mouse, 8K DPI, quiet clicks, USB-C charging.'),
    ('DEMO-CA-002', 'Logitech K380 Bluetooth Keyboard', 'Computer Accessories', '2995.00', 25,
     'Compact multi-device keyboard, connects up to 3 devices.'),
    ('DEMO-CA-003', 'SanDisk 1TB Extreme Portable SSD', 'Computer Accessories', '8999.00', 15,
     'USB-C portable SSD, up to 1050 MB/s, drop-resistant.'),
    ('DEMO-CA-004', 'Kingston 64GB USB 3.2 Pen Drive', 'Computer Accessories', '649.00', 60,
     'DataTraveler Exodia 64GB flash drive with key loop.'),
    ('DEMO-CL-001', 'Dell Inspiron 15 3530 Laptop', 'Computers and Laptops', '62990.00', 6,
     'Intel Core i5 13th Gen, 16GB RAM, 512GB SSD, 15.6" FHD, Windows 11.'),
    ('DEMO-CL-002', 'HP 14s Laptop (Ryzen 5)', 'Computers and Laptops', '45990.00', 6,
     'AMD Ryzen 5 7520U, 8GB RAM, 512GB SSD, 14" FHD, Windows 11.'),
    ('DEMO-CL-003', 'Lenovo IdeaCentre AIO 3 Desktop', 'Computers and Laptops', '58990.00', 4,
     '23.8" all-in-one desktop, Intel Core i5, 16GB RAM, 512GB SSD.'),
    ('DEMO-OS-001', 'JK Copier A4 Paper 75 GSM (500 Sheets)', 'Office Supplies', '349.00', 120,
     'Premium white A4 copier paper, one ream of 500 sheets.'),
    ('DEMO-OS-002', 'Classmate A4 Spiral Notebook (Pack of 6)', 'Office Supplies', '420.00', 50,
     'Single-line ruled, 160 pages each.'),
    ('DEMO-OS-003', 'HP 682 Black Ink Cartridge', 'Office Supplies', '999.00', 30,
     'Original HP ink cartridge, about 480 pages.'),
    ('DEMO-OS-004', 'Kangaro HP-45 Stapler', 'Office Supplies', '275.00', 40,
     'Heavy-duty stapler for up to 30 sheets, with staples.'),
    ('DEMO-NW-001', 'TP-Link Archer C6 AC1200 Router', 'Networking', '2799.00', 15,
     'Dual-band Wi-Fi router with 4 external antennas and MU-MIMO.'),
    ('DEMO-NW-002', 'D-Link 8-Port Gigabit Switch', 'Networking', '1699.00', 12,
     'Unmanaged desktop switch, plug and play, metal case.'),
    ('DEMO-NW-003', 'Cat6 LAN Cable 10m', 'Networking', '399.00', 45,
     'High-speed Cat6 Ethernet patch cable, 10 metres.'),
    ('DEMO-MA-001', 'Anker 20W USB-C Fast Charger', 'Mobile Accessories', '1499.00', 35,
     'Compact PD charger for phones and tablets.'),
    ('DEMO-MA-002', 'Mi 20000mAh Power Bank', 'Mobile Accessories', '2199.00', 25,
     '18W fast-charging power bank with dual USB output.'),
]

# key, days ago, hour, product code, quantity, supplier
DELIVERIES = [
    ('R1', 24, 11, 'DEMO-OS-001', 100, 'Shree Paper Distributors'),
    ('R2', 17, 15, 'DEMO-CA-004', 40, 'Kingston channel partner'),
    ('R3', 9, 12, 'DEMO-CL-002', 4, 'HP authorised distributor'),
]

# key, days ago, hour:minute, customer, phone, address, discount, items, payment, cancel (days later, reason) or None
SALES = [
    ('S01', 41, '10:25', 'Arjun Mehta', '98450 12873', '14, 3rd Cross, Jayanagar, Bengaluru 560041', '0',
     [('DEMO-CA-001', 1), ('DEMO-CA-002', 1)], 'UPI', None),
    ('S02', 40, '12:40', 'Sri Lakshmi Traders', '80 2665 4410', 'Avenue Road, Chickpet, Bengaluru 560053', '500',
     [('DEMO-OS-001', 20), ('DEMO-OS-004', 5), ('DEMO-OS-003', 4)], 'Bank transfer', None),
    ('S03', 38, '16:05', 'Priya Nair', '94470 33218', 'Flat 2B, Lake View Apartments, Kakkanad, Kochi 682030', '1000',
     [('DEMO-CL-002', 1), ('DEMO-CA-004', 2)], 'Credit card', None),
    ('S04', 37, '11:15', 'Walk-in Customer', '', '', '0',
     [('DEMO-MA-001', 2), ('DEMO-NW-003', 1)], 'Cash', None),
    ('S05', 35, '18:30', 'Rohan Kulkarni', '98220 41567', 'Karve Road, Kothrud, Pune 411038', '0',
     [('DEMO-EL-001', 1)], 'UPI', (2, 'Customer returned the item unopened within the return window.')),
    ('S06', 34, '13:50', 'Apex Software Solutions', '40 4852 7711', 'Plot 21, HITEC City, Madhapur, Hyderabad 500081', '2500',
     [('DEMO-CL-001', 2), ('DEMO-CA-001', 2), ('DEMO-NW-001', 1)], 'Bank transfer', None),
    ('S07', 32, '10:45', 'Fatima Sheikh', '99300 76524', 'Hill Road, Bandra West, Mumbai 400050', '0',
     [('DEMO-EL-002', 1), ('DEMO-MA-002', 1)], 'UPI', None),
    ('S08', 31, '17:20', 'Karthik Subramanian', '98410 55902', '22, Bazullah Road, T. Nagar, Chennai 600017', '200',
     [('DEMO-CA-003', 1), ('DEMO-CA-004', 3)], 'Debit card', None),
    ('S09', 29, '12:10', 'Green Leaf School', '80 2333 9045', 'Hennur Main Road, Bengaluru 560043', '1500',
     [('DEMO-OS-002', 15), ('DEMO-OS-001', 25), ('DEMO-OS-004', 10)], 'Cheque', None),
    ('S10', 27, '15:35', 'Ananya Iyer', '97890 21346', '5th Main, Malleshwaram, Bengaluru 560003', '0',
     [('DEMO-EL-004', 2), ('DEMO-MA-001', 1)], 'Cash', None),
    ('S11', 26, '19:05', 'Vikram Singh Rathore', '98290 64410', 'C-Scheme, Jaipur 302001', '0',
     [('DEMO-EL-003', 1), ('DEMO-NW-003', 2)], 'Credit card', (1, 'Order cancelled by customer before delivery.')),
    ('S12', 24, '11:30', 'Meera Joshi', '98190 87731', 'Gangapur Road, Nashik 422013', '300',
     [('DEMO-CL-003', 1), ('DEMO-CA-002', 1)], 'UPI', None),
    ('S13', 22, '14:20', 'Walk-in Customer', '', '', '0',
     [('DEMO-CA-004', 4)], 'Cash', None),
    ('S14', 21, '16:50', 'Rahul Verma', '98110 29384', 'Sector 15, Rohini, New Delhi 110089', '0',
     [('DEMO-NW-001', 1), ('DEMO-NW-002', 1), ('DEMO-NW-003', 3)], 'UPI', None),
    ('S15', 19, '10:05', 'Coastal Logistics Pvt Ltd', '484 266 1290', 'Willingdon Island, Kochi 682003', '3000',
     [('DEMO-CL-002', 2), ('DEMO-EL-003', 2), ('DEMO-CA-002', 2)], 'Bank transfer', None),
    ('S16', 17, '13:40', 'Sneha Reddy', '99490 11827', 'Road No. 12, Banjara Hills, Hyderabad 500034', '0',
     [('DEMO-EL-001', 1), ('DEMO-MA-001', 1)], 'Credit card', None),
    ('S17', 15, '18:15', 'Imran Khan', '98860 45213', 'Frazer Town, Bengaluru 560005', '0',
     [('DEMO-EL-002', 2)], 'UPI', (3, 'One speaker was faulty; customer chose a full refund.')),
    ('S18', 14, '12:25', 'Deepa Krishnan', '94440 70135', 'Anna Nagar West, Chennai 600040', '150',
     [('DEMO-OS-003', 3), ('DEMO-OS-001', 5)], 'Cash', None),
    ('S19', 12, '15:10', 'Bright Minds Coaching Centre', '20 2546 8832', 'FC Road, Shivajinagar, Pune 411005', '2000',
     [('DEMO-CL-001', 1), ('DEMO-NW-001', 1), ('DEMO-NW-003', 4), ('DEMO-OS-001', 10)], 'Bank transfer', None),
    ('S20', 10, '11:55', 'Aditya Rao', '97400 52619', 'Kadri Hills, Mangaluru 575004', '0',
     [('DEMO-CA-003', 1), ('DEMO-MA-002', 1)], 'UPI', None),
    ('S21', 8, '17:45', 'Walk-in Customer', '', '', '0',
     [('DEMO-MA-001', 1), ('DEMO-CA-004', 1)], 'Cash', None),
    ('S22', 6, '14:05', 'Neha Gupta', '98990 31458', 'DLF Phase 3, Gurugram 122002', '500',
     [('DEMO-CL-002', 1), ('DEMO-CA-001', 1)], 'Credit card', (1, 'Duplicate order placed by mistake.')),
    ('S23', 4, '10:40', 'Harish Patel', '98250 67309', 'C.G. Road, Navrangpura, Ahmedabad 380009', '0',
     [('DEMO-EL-004', 3), ('DEMO-OS-002', 4)], 'UPI', None),
    ('S24', 2, '16:30', 'Lakshmi Venkatesh', '98455 90214', 'BTM Layout 2nd Stage, Bengaluru 560076', '400',
     [('DEMO-EL-003', 1), ('DEMO-CA-002', 1), ('DEMO-MA-002', 1)], 'Debit card', None),
    ('S25', 0, 'recent', 'Suresh Babu', '99860 14572', 'Indiranagar 100 Feet Road, Bengaluru 560038', '0',
     [('DEMO-NW-002', 1), ('DEMO-NW-003', 2), ('DEMO-MA-001', 1)], 'UPI', None),
]


def is_original_database():
    name = str(connection.settings_dict['NAME'])
    if 'memory' in name:
        return False
    original = (Path(settings.BASE_DIR) / 'db.sqlite3').resolve()
    target = Path(name).resolve()
    return target == original or (target.exists() and original.exists() and os.path.samefile(target, original))


def check_database_is_safe(allow_original=False):
    """Return a description of the database, or raise CommandError if it is not a safe target.

    allow_original=True is only for an import into the real database that
    the owner approved (the command still asks for a typed confirmation).
    """
    name = str(connection.settings_dict['NAME'])
    if 'memory' in name:
        return 'in-memory test database'

    original = (Path(settings.BASE_DIR) / 'db.sqlite3').resolve()
    target = Path(name).resolve()

    if allow_original and is_original_database():
        return f'{target}  (THE ORIGINAL DATABASE)'
    if not os.environ.get('DJANGO_DB_PATH'):
        raise CommandError('DJANGO_DB_PATH is not set. Demo data is only added to a separate test database.')
    if target == original or (target.exists() and original.exists() and os.path.samefile(target, original)):
        raise CommandError(f'Refusing to run: {target} is the ORIGINAL database.')
    if (Path(settings.BASE_DIR) / 'backups').resolve() in target.parents:
        raise CommandError(f'Refusing to run on a backup file: {target}')
    if not target.exists():
        raise CommandError(f'{target} does not exist. Copy db.sqlite3 to it first.')
    return str(target)


def local_time(days_ago, hour, minute=0):
    day = timezone.localdate() - timedelta(days=days_ago)
    return timezone.make_aware(datetime(day.year, day.month, day.day, hour, minute))


class Command(BaseCommand):
    help = ('Add demo products and sales to the database chosen with DJANGO_DB_PATH. The original '
            'db.sqlite3 is refused unless --allow-original-database is given and confirmed.')

    def add_arguments(self, parser):
        parser.add_argument('--check-only', action='store_true',
                            help='Only show which database would be used; change nothing.')
        parser.add_argument('--allow-original-database', action='store_true',
                            help='Import into the ORIGINAL db.sqlite3 (only after a backup and the '
                                 "owner's approval). You must type IMPORT DEMO DATA to continue.")

    def handle(self, *args, **options):
        allow_original = options['allow_original_database']
        target = check_database_is_safe(allow_original=allow_original)
        self.stdout.write(f'Database: {target}')
        if options['check_only']:
            self.stdout.write(self.style.SUCCESS('Nothing was changed (--check-only).'))
            return
        if allow_original and is_original_database():
            self.stdout.write(self.style.WARNING(
                'You are about to add demo products, sales and stock records to your REAL database.\n'
                'Existing records are not changed. Make sure you have a backup.'))
            if input('Type IMPORT DEMO DATA to continue: ').strip() != 'IMPORT DEMO DATA':
                raise CommandError('Cancelled. Nothing was changed.')
        else:
            self.stdout.write(f'Original (never touched): {(Path(settings.BASE_DIR) / "db.sqlite3").resolve()}')

        cashier, manager = self.demo_users()
        counts = {k: 0 for k in ['products_created', 'products_skipped', 'deliveries_created',
                                 'deliveries_skipped', 'sales_created', 'sales_skipped', 'sales_cancelled']}

        for code, name, category, price, opening, description in PRODUCTS:
            counts['products_created' if self.add_product(code, name, category, price, opening, description)
                   else 'products_skipped'] += 1

        # Deliveries and sales are processed in date order, so stock never runs out.
        events = [(d[1], 0, 'delivery', d) for d in DELIVERIES] + [(s[1], 1, 'sale', s) for s in SALES]
        for _, _, kind, data in sorted(events, key=lambda e: (-e[0], e[1])):
            if kind == 'delivery':
                counts['deliveries_created' if self.add_delivery(*data) else 'deliveries_skipped'] += 1
            else:
                result = self.add_sale(data, cashier, manager)
                counts['sales_created' if result else 'sales_skipped'] += 1
                counts['sales_cancelled'] += result == 'cancelled'

        self.stdout.write(self.style.SUCCESS('Demo data finished.'))
        self.stdout.write(f"  Products:   {counts['products_created']} created, {counts['products_skipped']} skipped (already there)")
        self.stdout.write(f"  Deliveries: {counts['deliveries_created']} created, {counts['deliveries_skipped']} skipped")
        self.stdout.write(f"  Sales:      {counts['sales_created']} created ({counts['sales_cancelled']} of them cancelled), "
                          f"{counts['sales_skipped']} skipped")

    # ----- helpers -----

    def demo_users(self):
        users = []
        for username, role, last_name in [('demo_cashier', STAFF, 'Cashier'), ('demo_manager', ADMIN, 'Manager')]:
            user, created = User.objects.get_or_create(username=username,
                                                       defaults={'first_name': 'Demo', 'last_name': last_name})
            if created:
                user.set_unusable_password()
                user.save()
                assign_role(user, role)
            users.append(user)
        return users

    @transaction.atomic
    def add_product(self, code, name, category, price, opening, description):
        if Product.objects.filter(product_code__iexact=code).exists():
            return False
        product = Product.objects.create(product_code=code, product_name=name, category=category,
                                         price=Decimal(price), quantity=opening, description=description)
        record = StockTransaction.objects.create(product=product, quantity=opening, note=OPENING_NOTE,
                                                 transaction_type=StockTransaction.TransactionType.STOCK_IN)
        created = local_time(45, 10)
        Product.objects.filter(id=product.id).update(created_at=created)
        StockTransaction.objects.filter(id=record.id).update(date=created)
        return True

    @transaction.atomic
    def add_delivery(self, key, days_ago, hour, code, quantity, supplier):
        note = f'Received from {supplier} (delivery {key}) [demo]'
        if StockTransaction.objects.filter(note=note).exists():
            return False
        product = Product.objects.select_for_update().get(product_code=code)
        Product.objects.filter(id=product.id).update(quantity=F('quantity') + quantity)
        record = StockTransaction.objects.create(product=product, quantity=quantity, note=note,
                                                 transaction_type=StockTransaction.TransactionType.STOCK_IN)
        StockTransaction.objects.filter(id=record.id).update(date=local_time(days_ago, hour))
        return True

    @transaction.atomic
    def add_sale(self, data, cashier, manager):
        key, days_ago, at, customer, phone, address, discount, items, payment, cancel = data
        token = uuid.uuid5(TOKEN_NAMESPACE, f'demo-sale-{key}')
        if Sale.objects.filter(submission_token=token).exists():
            return None

        if at == 'recent':
            sold_at = timezone.now() - timedelta(minutes=40)
        else:
            hour, minute = map(int, at.split(':'))
            sold_at = local_time(days_ago, hour, minute)

        products = {p.product_code: p.id for p in Product.objects.filter(product_code__in=[c for c, _ in items])}
        sale, _ = create_sale(
            user=cashier if int(key[1:]) % 3 else manager,
            items=[(products[code], qty) for code, qty in items],
            customer_name=customer, customer_phone=phone, customer_address=address,
            discount=Decimal(discount), note=f'{DEMO_NOTE} - paid by {payment}', submission_token=token,
        )
        Sale.objects.filter(id=sale.id).update(created_at=sold_at)
        StockTransaction.objects.filter(transaction_type='OUT', note__contains=f'(sale #{sale.id})').update(date=sold_at)

        if cancel:
            days_later, reason = cancel
            cancel_sale(sale_id=sale.id, user=manager, reason=reason)
            cancelled_at = sold_at + timedelta(days=days_later, hours=1)
            Sale.objects.filter(id=sale.id).update(cancelled_at=cancelled_at)
            StockTransaction.objects.filter(transaction_type='IN', note__contains=f'(sale #{sale.id})') \
                .update(date=cancelled_at)
            return 'cancelled'
        return 'created'
