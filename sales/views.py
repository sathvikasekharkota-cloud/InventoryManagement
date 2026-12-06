from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone

from .forms import CancelSaleForm, SaleFilterForm, SaleForm, SaleItemFormSet
from .models import Sale, SaleItem
from .pdf import build_invoice_pdf
from .services import SaleError, SaleAlreadyCancelledError, cancel_sale, create_sale, get_tax_rate

# Login is required for every page (LoginRequiredMiddleware in settings.py).
# The decorators below check the user's role permissions:
#   sales.view_sale   -> Admin + Staff
#   sales.add_sale    -> Admin + Staff
#   sales.cancel_sale -> Admin only


def business_details():
    return getattr(settings, 'BUSINESS_DETAILS', {})


def get_sale_or_404(sale_id):
    return get_object_or_404(
        Sale.objects.select_related('created_by', 'cancelled_by'),
        id=sale_id
    )


# Sales Dashboard

@permission_required('sales.view_sale', raise_exception=True)
def sales_dashboard(request):

    completed = Sale.objects.filter(status=Sale.Status.COMPLETED)
    today = timezone.localdate()

    def summary(queryset):
        result = queryset.aggregate(amount=Sum('grand_total'), count=Count('id'))
        return {'amount': result['amount'] or 0, 'count': result['count']}

    best_sellers = (
        SaleItem.objects
        .filter(sale__status=Sale.Status.COMPLETED)
        .values('product__product_name', 'product__product_code')
        .annotate(quantity_sold=Sum('quantity'), revenue=Sum('line_total'))
        .order_by('-quantity_sold', '-revenue')[:5]
    )

    context = {
        'total': summary(completed),
        'today': summary(completed.filter(created_at__date=today)),
        'month': summary(completed.filter(created_at__year=today.year, created_at__month=today.month)),
        'recent_sales': Sale.objects.select_related('created_by')[:5],
        'best_sellers': best_sellers,
        'today_date': today,
    }

    return render(request, 'sales/dashboard.html', context)


# Create New Sale

@permission_required('sales.add_sale', raise_exception=True)
def sale_create(request):

    if request.method == 'POST':

        form = SaleForm(request.POST)
        formset = SaleItemFormSet(request.POST, prefix='items')

        if form.is_valid() and formset.is_valid():

            data = form.cleaned_data

            try:
                sale, created = create_sale(
                    user=request.user,
                    items=formset.get_items(),
                    customer_name=data['customer_name'],
                    customer_phone=data['customer_phone'],
                    customer_address=data['customer_address'],
                    discount=data['discount'],
                    note=data['note'],
                    submission_token=data['submission_token'],
                )

            except SaleError as error:
                # Nothing was saved; show the problem and keep what was typed
                messages.error(request, str(error))

            else:
                if created:
                    messages.success(
                        request,
                        f'Sale {sale.invoice_number} completed successfully! '
                        f'Total: ₹{sale.grand_total:,.2f}'
                    )
                else:
                    messages.info(request, f'This sale was already saved as {sale.invoice_number}.')

                return redirect('sale_detail', sale_id=sale.id)

    else:
        form = SaleForm()
        formset = SaleItemFormSet(prefix='items')

    context = {
        'form': form,
        'formset': formset,
        'tax_rate': get_tax_rate(),
    }

    return render(request, 'sales/sale_form.html', context)


# Sales History

@permission_required('sales.view_sale', raise_exception=True)
def sale_history(request):

    sales = Sale.objects.select_related('created_by').order_by('-created_at', '-id')
    has_any_sales = sales.exists()

    filter_form = SaleFilterForm(request.GET)
    selected_status = ''

    if filter_form.is_valid():

        search_query = filter_form.cleaned_data['q'].strip()
        selected_status = filter_form.cleaned_data['status']
        start_date = filter_form.cleaned_data['start_date']
        end_date = filter_form.cleaned_data['end_date']

        if search_query:
            sales = sales.filter(
                Q(invoice_number__icontains=search_query) |
                Q(customer_name__icontains=search_query)
            )

        if selected_status:
            sales = sales.filter(status=selected_status)

        if start_date:
            sales = sales.filter(created_at__date__gte=start_date)

        if end_date:
            sales = sales.filter(created_at__date__lte=end_date)

    paginator = Paginator(sales, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    is_filtered = any(
        request.GET.get(name)
        for name in ['q', 'status', 'start_date', 'end_date']
    )

    context = {
        'page_obj': page_obj,
        'filter_form': filter_form,
        'selected_status': selected_status,
        'has_any_sales': has_any_sales,
        'is_filtered': is_filtered,
    }

    return render(request, 'sales/sale_history.html', context)


# Sale Details

@permission_required('sales.view_sale', raise_exception=True)
def sale_detail(request, sale_id):

    sale = get_sale_or_404(sale_id)

    context = {
        'sale': sale,
        'items': sale.items.all(),
    }

    return render(request, 'sales/sale_detail.html', context)


# Printable Invoice

@permission_required('sales.view_sale', raise_exception=True)
def sale_invoice(request, sale_id):

    sale = get_sale_or_404(sale_id)

    context = {
        'sale': sale,
        'items': sale.items.all(),
        'business': business_details(),
    }

    return render(request, 'sales/invoice.html', context)


# Invoice PDF Download

@permission_required('sales.view_sale', raise_exception=True)
def sale_invoice_pdf(request, sale_id):

    sale = get_sale_or_404(sale_id)
    pdf_bytes = build_invoice_pdf(sale, business_details())

    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{sale.invoice_number}.pdf"'
    return response


# Cancel Sale (Admin only)

@permission_required('sales.cancel_sale', raise_exception=True)
def sale_cancel(request, sale_id):

    sale = get_sale_or_404(sale_id)

    if sale.is_cancelled:
        messages.error(request, f'Sale {sale.invoice_number} has already been cancelled.')
        return redirect('sale_detail', sale_id=sale.id)

    if request.method == 'POST':

        form = CancelSaleForm(request.POST)

        if form.is_valid():
            try:
                cancel_sale(sale_id=sale.id, user=request.user, reason=form.cleaned_data['reason'])
            except SaleAlreadyCancelledError:
                messages.error(request, f'Sale {sale.invoice_number} has already been cancelled.')
            else:
                messages.success(
                    request,
                    f'Sale {sale.invoice_number} was cancelled. All items were returned to stock.'
                )
            return redirect('sale_detail', sale_id=sale.id)

    else:
        form = CancelSaleForm()

    context = {
        'sale': sale,
        'items': sale.items.all(),
        'form': form,
    }

    return render(request, 'sales/sale_cancel.html', context)
