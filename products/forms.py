
from django import forms
from .models import Product


# Used by Add Product.
# The quantity entered here is the OPENING stock; the view records it
# as a "Stock In" transaction so the history is complete.

class ProductForm(forms.ModelForm):

    class Meta:
        model = Product

        fields = [
            'product_name',
            'product_code',
            'category',
            'price',
            'quantity',
            'description',
        ]


# Used by Edit Product.
# Quantity is NOT here on purpose: stock may only change through
# Stock In / Stock Out, so every change is recorded in the history.

class ProductEditForm(forms.ModelForm):

    class Meta:
        model = Product

        fields = [
            'product_name',
            'product_code',
            'category',
            'price',
            'description',
        ]
