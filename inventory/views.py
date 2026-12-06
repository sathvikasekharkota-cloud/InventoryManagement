from django.contrib import messages
from django.contrib.auth.decorators import permission_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import render, redirect

from products.models import Product
from .forms import StockTransactionForm, TransactionFilterForm
from .models import StockTransaction


# Login is required for every page (LoginRequiredMiddleware in settings.py).
# The decorators below check the user's role permissions.


# Stock IN View (Admin + Staff)

@permission_required('inventory.add_stocktransaction', raise_exception=True)
def stock_in(request):

    if request.method == 'POST':

        form = StockTransactionForm(request.POST)

        if form.is_valid():

            product = form.cleaned_data['product']
            quantity = form.cleaned_data['quantity']

            # Both steps succeed together, or neither is saved
            with transaction.atomic():

                # Increase stock inside the database
                Product.objects.filter(id=product.id).update(
                    quantity=F('quantity') + quantity
                )

                # Save the history record
                stock_transaction = form.save(commit=False)
                stock_transaction.transaction_type = StockTransaction.TransactionType.STOCK_IN
                stock_transaction.save()

            product.refresh_from_db()

            messages.success(
                request,
                f'Stock added successfully! {quantity} added to '
                f'{product.product_name}. New stock: {product.quantity}.'
            )
            return redirect('stock_in')

    else:
        form = StockTransactionForm()

    context = {
        'form': form
    }

    return render(
        request,
        'inventory/stock_in.html',
        context
    )


# Stock OUT View (Admin + Staff)

@permission_required('inventory.add_stocktransaction', raise_exception=True)
def stock_out(request):

    if request.method == 'POST':

        form = StockTransactionForm(request.POST)

        if form.is_valid():

            product = form.cleaned_data['product']
            quantity = form.cleaned_data['quantity']

            # Both steps succeed together, or neither is saved
            with transaction.atomic():

                # Decrease stock ONLY if there is enough.
                # The check and the update happen in one database step,
                # so two people can't take the same items at the same time.
                updated = Product.objects.filter(
                    id=product.id,
                    quantity__gte=quantity
                ).update(
                    quantity=F('quantity') - quantity
                )

                if updated:
                    # Save the history record
                    stock_transaction = form.save(commit=False)
                    stock_transaction.transaction_type = StockTransaction.TransactionType.STOCK_OUT
                    stock_transaction.save()

            product.refresh_from_db()

            if updated:
                messages.success(
                    request,
                    f'Stock removed successfully! {quantity} issued from '
                    f'{product.product_name}. New stock: {product.quantity}.'
                )
                return redirect('stock_out')

            messages.error(
                request,
                f'Not enough stock for {product.product_name}. '
                f'Available: {product.quantity}, requested: {quantity}.'
            )

    else:
        form = StockTransactionForm()

    context = {
        'form': form
    }

    return render(
        request,
        'inventory/stock_out.html',
        context
    )


# Stock Transaction History View (Admin + Staff)

@permission_required('inventory.view_stocktransaction', raise_exception=True)
def transaction_history(request):

    # select_related loads each transaction's product in the same query
    transactions = StockTransaction.objects.select_related(
        'product'
    ).order_by('-date', '-id')

    # Is there any transaction at all? (used for the "empty" message)
    has_any_transactions = transactions.exists()

    # Read and check the filters from the address bar (?q=...&type=...)
    filter_form = TransactionFilterForm(request.GET)

    selected_type = ''
    search_query = ''

    if filter_form.is_valid():

        search_query = filter_form.cleaned_data['q'].strip()
        selected_type = filter_form.cleaned_data['type']
        start_date = filter_form.cleaned_data['start_date']
        end_date = filter_form.cleaned_data['end_date']

        # Filter by type: IN or OUT
        if selected_type:
            transactions = transactions.filter(transaction_type=selected_type)

        # Search by product name or code
        if search_query:
            transactions = transactions.filter(
                Q(product__product_name__icontains=search_query) |
                Q(product__product_code__icontains=search_query)
            )

        # Date range (both dates are included)
        if start_date:
            transactions = transactions.filter(date__date__gte=start_date)

        if end_date:
            transactions = transactions.filter(date__date__lte=end_date)

    # Show 20 transactions per page: ?page=2
    paginator = Paginator(transactions, 20)
    page_obj = paginator.get_page(request.GET.get('page'))

    # Are any filters switched on?
    is_filtered = any(
        request.GET.get(name)
        for name in ['q', 'type', 'start_date', 'end_date']
    )

    context = {
        'page_obj': page_obj,
        'filter_form': filter_form,
        'selected_type': selected_type,
        'search_query': search_query,
        'has_any_transactions': has_any_transactions,
        'is_filtered': is_filtered,
    }

    return render(
        request,
        'inventory/transaction_history.html',
        context
    )
