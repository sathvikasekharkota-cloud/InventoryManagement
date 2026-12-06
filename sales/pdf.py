"""
Invoice PDF, drawn with ReportLab.

Fonts
-----
The PDF uses a Unicode font (by default "Nirmala UI", which comes with
Windows 10/11). It has English, the rupee sign (₹) and the main Indian
scripts: Hindi/Marathi (Devanagari), Bengali, Gujarati, Punjabi, Tamil,
Telugu, Kannada, Malayalam and Odia.

Hindi and other Indian scripts need "shaping" (joining letters and
vowel signs correctly). ReportLab does this with the `uharfbuzz` package.

The font files are set in settings.INVOICE_PDF_FONTS. If they cannot be
loaded (for example on a server without that font), the PDF still works
with the built-in Helvetica font, but then ₹ is written as "Rs." and
non-English letters show as "?".
"""

import io
import logging
import unicodedata
from functools import lru_cache

from django.conf import settings
from django.utils import timezone
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import ShapedStr, TTFont, shapeStr
from reportlab.pdfgen import canvas

logger = logging.getLogger(__name__)

PAGE_WIDTH, PAGE_HEIGHT = A4     # 595 x 842 points (1 point = 1/72 inch)
MARGIN = 45

TEAL = (0.157, 0.392, 0.482)        # #28647b, same as the website
DARK_TEAL = (0.141, 0.341, 0.420)   # #24576b
GREY = (0.45, 0.45, 0.45)
RED = (0.86, 0.21, 0.27)
GREEN = (0.08, 0.42, 0.26)
BLACK = (0, 0, 0)

REGULAR = 'InvoiceFont'
BOLD = 'InvoiceFont-Bold'


@lru_cache(maxsize=None)
def _load_fonts(regular_path, regular_index, bold_path, bold_index):
    """Register the Unicode fonts once. Returns True if they can be used."""
    try:
        pdfmetrics.registerFont(TTFont(REGULAR, regular_path, subfontIndex=regular_index))
        pdfmetrics.registerFont(TTFont(BOLD, bold_path, subfontIndex=bold_index))
        return True
    except Exception as error:      # missing file, unreadable font, ...
        logger.warning('Invoice PDF: could not load Unicode font (%s). Using Helvetica.', error)
        return False


def unicode_fonts_available():
    fonts = getattr(settings, 'INVOICE_PDF_FONTS', {})
    regular = fonts.get('regular', {})
    bold = fonts.get('bold', regular)
    if not regular.get('path'):
        return False
    return _load_fonts(str(regular['path']), regular.get('index', 0),
                       str(bold['path']), bold.get('index', 0))


def _needs_shaping(text):
    # Indian scripts are in the Unicode range U+0900 to U+0DFF
    return any('ऀ' <= ch <= '෿' for ch in text)


class InvoicePDF:
    """A thin wrapper around a ReportLab canvas.

    Every piece of text that is drawn is also remembered in `self.texts`,
    so the tests can check what the invoice says.
    """

    def __init__(self):
        self.buffer = io.BytesIO()
        self.canvas = canvas.Canvas(self.buffer, pagesize=A4, pageCompression=1)
        self.unicode = unicode_fonts_available()
        self.texts = []
        self.page_count = 1

    # ----- text helpers -----

    def font(self, bold):
        if self.unicode:
            return BOLD if bold else REGULAR
        return 'Helvetica-Bold' if bold else 'Helvetica'

    def prepare(self, text, size, bold=False):
        """Return (text ready to draw, its width in points)."""
        text = str(text).replace('\r', '').replace('\t', ' ').replace('\n', ' ')
        font = self.font(bold)

        if not self.unicode:
            text = text.replace('₹', 'Rs. ')
            text = text.encode('cp1252', 'replace').decode('cp1252')
            return text, pdfmetrics.stringWidth(text, font, size)

        if _needs_shaping(text):
            shaped = shapeStr(text, font, size)
            if isinstance(shaped, ShapedStr):
                width = sum(g.x_advance for g in shaped.__shapeData__) * size / 1000
                return shaped, width
        return text, pdfmetrics.stringWidth(text, font, size)

    def fit(self, text, size, max_width, bold=False):
        """Shorten text with '...' so it fits in max_width."""
        text = str(text)
        if self.prepare(text, size, bold)[1] <= max_width:
            return text
        while text and self.prepare(text + '...', size, bold)[1] > max_width:
            text = text[:-1]
            # Do not leave a vowel sign or virama hanging on its own
            while text and unicodedata.category(text[-1]).startswith('M'):
                text = text[:-1]
        return text.rstrip() + '...'

    def text(self, x, y, text, size=10, bold=False, color=BLACK, align='left'):
        self.texts.append(str(text))
        drawable, width = self.prepare(text, size, bold)
        if align == 'right':
            x -= width
        elif align == 'center':
            x -= width / 2
        c = self.canvas
        c.setFillColorRGB(*color)
        c.setFont(self.font(bold), size)
        c.drawString(x, y, drawable)

    # ----- shapes and pages -----

    def line(self, x1, y1, x2, y2, width=0.5, color=(0.8, 0.8, 0.8)):
        self.canvas.setStrokeColorRGB(*color)
        self.canvas.setLineWidth(width)
        self.canvas.line(x1, y1, x2, y2)

    def rect(self, x, y, w, h, color):
        self.canvas.setFillColorRGB(*color)
        self.canvas.rect(x, y, w, h, stroke=0, fill=1)

    def new_page(self):
        self.canvas.showPage()
        self.page_count += 1

    def money(self, amount):
        return f'₹{amount:,.2f}'

    def build(self):
        self.canvas.showPage()
        self.canvas.save()
        return self.buffer.getvalue()


def render_invoice(sale, business):
    """Draw the invoice for a sale. Returns the InvoicePDF (not yet saved)."""

    pdf = InvoicePDF()
    pdf.canvas.setTitle(f'Invoice {sale.invoice_number}')
    pdf.canvas.setAuthor(business.get('name', ''))
    left, right = MARGIN, PAGE_WIDTH - MARGIN
    money = pdf.money

    # Table columns: (title, x position, alignment)
    columns = [('#', left + 6, 'left'), ('Product', left + 30, 'left'), ('Code', left + 250, 'left'),
               ('Qty', left + 345, 'right'), ('Unit Price', left + 425, 'right'), ('Amount', right - 6, 'right')]

    def table_header(y):
        pdf.rect(left, y - 6, right - left, 20, TEAL)
        for title, x, align in columns:
            pdf.text(x, y, title, 9, bold=True, color=(1, 1, 1), align=align)
        return y - 22

    # ----- Header: business details and invoice title -----
    y = PAGE_HEIGHT - MARGIN - 10
    pdf.text(left, y, pdf.fit(business.get('name', ''), 18, 330, bold=True), 18, bold=True, color=DARK_TEAL)
    pdf.text(right, y, 'INVOICE', 20, bold=True, color=TEAL, align='right')

    y -= 18
    for line in [business.get('address', ''), business.get('phone', ''), business.get('email', '')]:
        if line:
            pdf.text(left, y, pdf.fit(line, 9, 300), 9, color=GREY)
            y -= 12
    if business.get('tax_id'):
        pdf.text(left, y, f"GSTIN: {business['tax_id']}", 9, color=GREY)
        y -= 12

    date_text = timezone.localtime(sale.created_at).strftime('%d %b %Y, %I:%M %p')
    info_y = PAGE_HEIGHT - MARGIN - 28
    pdf.text(right, info_y, f'Invoice No: {sale.invoice_number}', 10, bold=True, align='right')
    pdf.text(right, info_y - 14, f'Date: {date_text}', 9, align='right')
    pdf.text(right, info_y - 28, f'Status: {sale.get_status_display()}', 9, bold=True,
             color=RED if sale.is_cancelled else GREEN, align='right')

    y = min(y, info_y - 40) - 8
    pdf.line(left, y, right, y, 1, TEAL)

    # ----- Customer -----
    y -= 20
    pdf.text(left, y, 'BILL TO', 9, bold=True, color=GREY)
    y -= 15
    pdf.text(left, y, pdf.fit(sale.customer_name, 11, 330, bold=True), 11, bold=True)
    for line in [sale.customer_phone] + sale.customer_address.splitlines():
        if line.strip():
            y -= 13
            pdf.text(left, y, pdf.fit(line.strip(), 9, 300), 9)

    pdf.text(right, y + 13 if sale.customer_phone or sale.customer_address else y,
             f'Served by: {sale.created_by.get_username()}', 9, color=GREY, align='right')

    # ----- Items table -----
    y = table_header(y - 30)

    for number, item in enumerate(sale.items.all(), start=1):
        if y < MARGIN + 140:
            pdf.text(right, MARGIN - 15, 'Continued on next page...', 8, color=GREY, align='right')
            pdf.new_page()
            y = table_header(PAGE_HEIGHT - MARGIN - 10)
        pdf.text(columns[0][1], y, str(number), 9)
        pdf.text(columns[1][1], y, pdf.fit(item.product_name, 9, 210), 9)
        pdf.text(columns[2][1], y, pdf.fit(item.product_code, 9, 80), 9)
        pdf.text(columns[3][1], y, str(item.quantity), 9, align='right')
        pdf.text(columns[4][1], y, money(item.unit_price), 9, align='right')
        pdf.text(columns[5][1], y, money(item.line_total), 9, align='right')
        pdf.line(left, y - 7, right, y - 7)
        y -= 20

    # ----- Totals -----
    y -= 10
    label_x, value_x = right - 170, right - 6
    rows = [('Subtotal', money(sale.subtotal))]
    if sale.discount:
        rows.append(('Discount', '- ' + money(sale.discount)))
    if sale.tax_rate:
        rows.append((f'Tax ({sale.tax_rate.normalize():f}%)', money(sale.tax_amount)))
    for label, value in rows:
        pdf.text(label_x, y, label, 10)
        pdf.text(value_x, y, value, 10, align='right')
        y -= 16
    pdf.rect(label_x - 10, y - 8, right - label_x + 10, 24, (0.93, 0.96, 0.97))
    pdf.text(label_x, y, 'Grand Total', 12, bold=True, color=DARK_TEAL)
    pdf.text(value_x, y, money(sale.grand_total), 12, bold=True, color=DARK_TEAL, align='right')

    # ----- Cancelled notice / note / footer -----
    y -= 40
    if sale.is_cancelled:
        cancelled_on = timezone.localtime(sale.cancelled_at).strftime('%d %b %Y, %I:%M %p')
        pdf.text(left, y, f'CANCELLED on {cancelled_on}. Items were returned to stock.', 10, bold=True, color=RED)
        y -= 14
        if sale.cancel_reason:
            pdf.text(left, y, pdf.fit(f'Reason: {sale.cancel_reason}', 9, right - left), 9, color=RED)
            y -= 14
    if sale.note:
        pdf.text(left, y, pdf.fit(f'Note: {sale.note}', 9, right - left), 9, color=GREY)

    pdf.line(left, MARGIN + 20, right, MARGIN + 20)
    pdf.text(PAGE_WIDTH / 2, MARGIN + 6, business.get('footer') or 'Thank you for your business!', 9,
             color=GREY, align='center')

    return pdf


def build_invoice_pdf(sale, business):
    """Draw the invoice for a sale and return the PDF file as bytes."""
    return render_invoice(sale, business).build()
