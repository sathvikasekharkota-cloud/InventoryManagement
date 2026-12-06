
from django.shortcuts import render, redirect,  get_object_or_404
from django.db import transaction
from django.db.models import Q, ProtectedError
from django.contrib import messages
from django.contrib.auth.decorators import permission_required

from inventory.models import StockTransaction
from .models import Product
from .forms import ProductForm, ProductEditForm

# Note: every page already requires login, because
# LoginRequiredMiddleware is switched on in settings.py.
# The decorators below add the ROLE checks. raise_exception=True
# shows the "Access Denied" (403) page instead of a login loop.


# Dashboard View (any logged-in user)

def product_dashboard(request):

    products = Product.objects.all()

    total_products = products.count()

    total_stock = sum(
        product.quantity for product in products
    )

    low_stock = products.filter(quantity__lte=5).count()

    stock_value = sum(
        product.price * product.quantity
        for product in products
    )

    recent_products = products.order_by('-created_at')[:5]

    context = {
        'total_products': total_products,
        'total_stock': total_stock,
        'low_stock': low_stock,
        'stock_value': stock_value,
        'recent_products': recent_products,
    }

    return render(
        request,
        'products/dashboard.html',
        context
    )


# Product List View with Search (Admin + Staff)

@permission_required('products.view_product', raise_exception=True)
def product_list(request):

    products = Product.objects.all().order_by('-created_at')

    search_query = request.GET.get('q', '').strip()

    if search_query:
        products = products.filter(
            Q(product_name__icontains=search_query) |
            Q(product_code__icontains=search_query) |
            Q(category__icontains=search_query)
        )

    context = {
        'products': products,
    }

    return render(
        request,
        'products/product_list.html',
        context
    )



# Add Product View (Admin only)

@permission_required('products.add_product', raise_exception=True)
def add_product(request):

    if request.method == 'POST':

        form = ProductForm(request.POST)

        if form.is_valid():

            # Save the product and its opening stock together
            with transaction.atomic():

                product = form.save()

                if product.quantity > 0:
                    StockTransaction.objects.create(
                        product=product,
                        transaction_type=StockTransaction.TransactionType.STOCK_IN,
                        quantity=product.quantity,
                        note='Opening stock (entered when the product was added)'
                    )

            messages.success(request, 'Product added successfully!')
            return redirect('product_list')

    else:
        form = ProductForm()

    context = {
        'form': form
    }

    return render(
        request,
        'products/add_product.html',
        context
    )



# Edit Product View (Admin only)

@permission_required('products.change_product', raise_exception=True)
def edit_product(request, product_id):

    product = get_object_or_404(Product, id=product_id)

    if request.method == 'POST':

        form = ProductEditForm(request.POST, instance=product)

        if form.is_valid():

            # Save ONLY the fields on the form. Quantity is never written
            # here, so a Stock In/Out made meanwhile is not overwritten.
            product = form.save(commit=False)
            product.save(update_fields=ProductEditForm.Meta.fields)

            messages.success(request, 'Product updated successfully!')
            return redirect('product_list')

    else:
        form = ProductEditForm(instance=product)

    context = {
        'form': form,
        'product': product
    }

    return render(
        request,
        'products/edit_product.html',
        context
    )



# Delete Product View (Admin only)

@permission_required('products.delete_product', raise_exception=True)
def delete_product(request, product_id):

    product = get_object_or_404(Product, id=product_id)

    if request.method == 'POST':

        try:
            product.delete()
        except ProtectedError:
            # The product has stock history, which must be kept
            messages.error(
                request,
                f'"{product.product_name}" cannot be deleted because it has '
                f'stock transaction history.'
            )
            return redirect('product_list')

        messages.success(request, 'Product deleted successfully!')
        return redirect('product_list')

    context = {
        'product': product,
        'transaction_count': product.stock_transactions.count(),
    }

    return render(
        request,
        'products/delete_product.html',
        context
    )
