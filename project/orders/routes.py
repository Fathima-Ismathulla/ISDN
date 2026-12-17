"""
Order Management Module - Browse Products, Cart, Process Order, Order History
"""
import uuid
import os
from datetime import datetime
from decimal import Decimal

from flask import (
    Blueprint, render_template, redirect, url_for, flash,
    request, session
)
from flask_login import login_required, current_user

from project.models import (
    db, RDC, Category, Product, Inventory,
    Order, OrderItem, StockMovement, StockAlert,
    Invoice, InvoiceItem
)

orders = Blueprint('orders', __name__)

ORDER_ROLES = {'Admin', 'Customer', 'RDC_Staff', 'Manager'}

# Google Maps API Key
GOOGLE_MAPS_API_KEY = os.getenv('GOOGLE_MAPS_API_KEY', 'AIzaSyBRA5PobArE39mFtZJa5FuoXttX5rtIh_Q')


def role_required(*roles):
    """Restrict access to named roles."""
    from functools import wraps
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if current_user.role.role_name not in roles:
                from flask import abort
                abort(403)
            return f(*args, **kwargs)
        return wrapper
    return decorator


def _generate_order_ref():
    return f"ORD-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"


def _generate_invoice_number():
    return f"INV-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"


def _get_cart():
    """Get cart from session. Format: {product_id: {quantity, rdc_id}}"""
    return session.get('cart', {})


def _set_cart(cart):
    session['cart'] = cart
    session.modified = True


def _get_available_stock(product_id, rdc_id=None):
    """Get available quantity for a product. If rdc_id given, at that RDC; else sum across RDCs."""
    q = db.session.query(db.func.coalesce(db.func.sum(Inventory.quantity), 0)).filter(
        Inventory.product_id == product_id
    )
    if rdc_id:
        q = q.filter(Inventory.rdc_id == rdc_id)
    return int(q.scalar() or 0)


def _get_best_rdc_for_product(product_id):
    """Return RDC with most stock for product, or user's assigned RDC if it has stock."""
    inv = (
        Inventory.query.filter_by(product_id=product_id)
        .filter(Inventory.quantity > 0)
        .order_by(Inventory.quantity.desc())
        .first()
    )
    return inv.rdc_id if inv else None


def _deduct_stock(product_id, rdc_id, quantity, order_id, reason=None):
    """Deduct stock and record movement."""
    inv = Inventory.query.filter_by(product_id=product_id, rdc_id=rdc_id).first()
    if not inv or inv.quantity < quantity:
        raise ValueError(f"Insufficient stock for product at selected RDC. Available: {inv.quantity if inv else 0}")

    before = inv.quantity
    inv.quantity -= quantity

    movement = StockMovement(
        inventory_id=inv.inventory_id,
        movement_type='OUT',
        quantity_change=-quantity,
        quantity_before=before,
        quantity_after=inv.quantity,
        reference_type='order',
        reference_id=order_id,
        reason=reason or f"Order fulfillment",
        performed_by=current_user.id,
    )
    db.session.add(movement)

    if inv.is_low_stock:
        existing = StockAlert.query.filter_by(inventory_id=inv.inventory_id, is_resolved=False).first()
        if not existing:
            alert = StockAlert(
                inventory_id=inv.inventory_id,
                alert_type='LOW_STOCK',
                message=f"Low stock: {inv.product.name} at {inv.rdc.name} — {inv.quantity} remaining",
            )
            db.session.add(alert)
    else:
        StockAlert.query.filter_by(inventory_id=inv.inventory_id, is_resolved=False).update(
            {'is_resolved': True, 'resolved_at': datetime.utcnow()}
        )


# ---------------------------------------------------------------------------
# 1. BROWSE PRODUCTS
# ---------------------------------------------------------------------------

@orders.route('/orders/products')
@login_required
@role_required('Admin', 'Customer', 'RDC_Staff', 'Manager')
def browse_products():
    """Browse products with availability across RDCs."""
    categories = Category.query.order_by(Category.name).all()
    category_id = request.args.get('category_id', type=int)
    search = request.args.get('search', '').strip()

    query = Product.query.filter_by(is_active=True)
    if category_id:
        query = query.filter_by(category_id=category_id)
    if search:
        query = query.filter(
            db.or_(
                Product.name.ilike(f'%{search}%'),
                Product.sku.ilike(f'%{search}%'),
            )
        )
    products = query.order_by(Product.name).all()

    # Enrich with total available stock and best RDC
    product_data = []
    for p in products:
        total_stock = _get_available_stock(p.product_id)
        best_rdc_id = _get_best_rdc_for_product(p.product_id)
        product_data.append({
            'product': p,
            'total_stock': total_stock,
            'best_rdc_id': best_rdc_id,
        })

    cart_count = sum(item['quantity'] for item in _get_cart().values())

    return render_template(
        'orders/browse_products.html',
        product_data=product_data,
        categories=categories,
        selected_category=category_id,
        search_term=search,
        cart_count=cart_count,
    )


@orders.route('/orders/products/add-to-cart', methods=['POST'])
@login_required
@role_required('Admin', 'Customer', 'RDC_Staff', 'Manager')
def add_to_cart():
    product_id = request.form.get('product_id', type=int)
    quantity = request.form.get('quantity', type=int, default=1)
    rdc_id = request.form.get('rdc_id', type=int)

    if not product_id or quantity <= 0:
        flash('Invalid product or quantity.', 'danger')
        return redirect(url_for('orders.browse_products'))

    product = Product.query.get_or_404(product_id)
    if not product.is_active:
        flash('Product is not available.', 'danger')
        return redirect(url_for('orders.browse_products'))

    # Determine RDC: use form value, else user's RDC, else best RDC with stock
    if not rdc_id and current_user.rdc_id:
        rdc_id = current_user.rdc_id if _get_available_stock(product_id, current_user.rdc_id) > 0 else None
    if not rdc_id:
        rdc_id = _get_best_rdc_for_product(product_id)

    if not rdc_id:
        flash(f'No stock available for {product.name}.', 'warning')
        return redirect(url_for('orders.browse_products'))

    available = _get_available_stock(product_id, rdc_id)
    if quantity > available:
        flash(f'Only {available} units available for {product.name}. Added {available} to cart.', 'warning')
        quantity = available

    cart = _get_cart()
    key = f"{product_id}_{rdc_id}"
    existing = cart.get(key, {'quantity': 0, 'rdc_id': rdc_id})
    new_qty = existing['quantity'] + quantity
    if new_qty > available:
        new_qty = available
        flash(f'Adjusted to available stock: {available} units.', 'info')
    cart[key] = {'quantity': new_qty, 'rdc_id': rdc_id}
    _set_cart(cart)

    flash(f'Added {quantity} x {product.name} to cart.', 'success')
    return redirect(request.referrer or url_for('orders.browse_products'))


# ---------------------------------------------------------------------------
# 2. CART
# ---------------------------------------------------------------------------

@orders.route('/orders/cart')
@login_required
@role_required('Admin', 'Customer', 'RDC_Staff', 'Manager')
def cart():
    """View and manage cart."""
    cart_data = _get_cart()
    items = []
    total = Decimal('0')

    for key, data in cart_data.items():
        parts = key.split('_')
        product_id = int(parts[0])
        rdc_id = int(data['rdc_id'])
        quantity = data['quantity']

        product = Product.query.get(product_id)
        rdc = RDC.query.get(rdc_id)
        if not product or not rdc:
            continue

        available = _get_available_stock(product_id, rdc_id)
        if quantity > available:
            quantity = available
            cart_data[key] = {'quantity': quantity, 'rdc_id': rdc_id}
            _set_cart(cart_data)

        line_total = Decimal(str(product.unit_price)) * quantity
        total += line_total
        items.append({
            'key': key,
            'product': product,
            'rdc': rdc,
            'quantity': quantity,
            'available': available,
            'unit_price': product.unit_price,
            'line_total': line_total,
        })

    return render_template('orders/cart.html', items=items, total=total)


@orders.route('/orders/cart/update', methods=['POST'])
@login_required
@role_required('Admin', 'Customer', 'RDC_Staff', 'Manager')
def update_cart():
    key = request.form.get('key')
    quantity = request.form.get('quantity', type=int)
    action = request.form.get('action')  # 'update' or 'remove'

    cart = _get_cart()
    if key not in cart:
        flash('Item not found in cart.', 'warning')
        return redirect(url_for('orders.cart'))

    if action == 'remove':
        del cart[key]
        _set_cart(cart)
        flash('Item removed from cart.', 'info')
        return redirect(url_for('orders.cart'))

    if quantity <= 0:
        del cart[key]
        _set_cart(cart)
        flash('Item removed from cart.', 'info')
        return redirect(url_for('orders.cart'))

    parts = key.split('_')
    product_id = int(parts[0])
    rdc_id = cart[key]['rdc_id']
    available = _get_available_stock(product_id, rdc_id)
    quantity = min(quantity, available)
    cart[key] = {'quantity': quantity, 'rdc_id': rdc_id}
    _set_cart(cart)

    flash('Cart updated.', 'success')
    return redirect(url_for('orders.cart'))


@orders.route('/orders/cart/clear', methods=['POST'])
@login_required
@role_required('Admin', 'Customer', 'RDC_Staff', 'Manager')
def clear_cart():
    _set_cart({})
    flash('Cart cleared.', 'info')
    return redirect(url_for('orders.cart'))


# ---------------------------------------------------------------------------
# 3. PROCESS ORDER (Checkout)
# ---------------------------------------------------------------------------

@orders.route('/orders/checkout', methods=['GET', 'POST'])
@login_required
@role_required('Admin', 'Customer', 'RDC_Staff', 'Manager')
def process_order():
    """Checkout and place order."""
    cart_data = _get_cart()
    
    # Check if specific items are selected for checkout
    selected_items = request.form.get('selected_items') or request.args.get('selected_items')
    if selected_items:
        try:
            import json
            selected_keys = json.loads(selected_items)
            # Filter cart to only selected items
            cart_data = {k: v for k, v in cart_data.items() if k in selected_keys}
        except (json.JSONDecodeError, TypeError):
            pass
    
    if not cart_data:
        return render_template(
            'orders/checkout.html',
            items=[],
            total=Decimal('0'),
            primary_rdc=None,
            cart_empty=True,
            api_key=GOOGLE_MAPS_API_KEY,
        )

    # Build cart items for display
    items = []
    total = Decimal('0')
    rdc_ids = set()

    for key, data in cart_data.items():
        product_id = int(key.split('_')[0])
        rdc_id = data['rdc_id']
        quantity = data['quantity']
        product = Product.query.get(product_id)
        rdc = RDC.query.get(rdc_id)
        if not product or not rdc:
            continue
        available = _get_available_stock(product_id, rdc_id)
        if quantity > available:
            flash(f'Stock reduced for {product.name}. Only {available} available.', 'warning')
            quantity = available
            cart_data[key] = {'quantity': quantity, 'rdc_id': rdc_id}
            _set_cart(cart_data)
        line_total = Decimal(str(product.unit_price)) * quantity
        total += line_total
        rdc_ids.add(rdc_id)
        items.append({
            'key': key,
            'product': product,
            'rdc': rdc,
            'quantity': quantity,
            'unit_price': product.unit_price,
            'line_total': line_total,
        })

    if not items:
        return render_template(
            'orders/checkout.html',
            items=[],
            total=Decimal('0'),
            primary_rdc=None,
            cart_empty=True,
            api_key=GOOGLE_MAPS_API_KEY,
        )

    # For multi-RDC cart, we need to split or pick primary. Simplify: use first RDC for order header.
    primary_rdc_id = next(iter(rdc_ids))
    if len(rdc_ids) > 1:
        # Multiple RDCs - use user's RDC if in set, else first
        if current_user.rdc_id and current_user.rdc_id in rdc_ids:
            primary_rdc_id = current_user.rdc_id
        else:
            primary_rdc_id = min(rdc_ids)  # deterministic

    if request.method == 'POST':
        delivery_address = request.form.get('delivery_address', '').strip()
        notes = request.form.get('notes', '').strip()
        
        # Get delivery coordinates from form
        delivery_lat = request.form.get('delivery_lat')
        delivery_lng = request.form.get('delivery_lng')
        
        # Convert to float if provided
        try:
            delivery_lat = float(delivery_lat) if delivery_lat else None
            delivery_lng = float(delivery_lng) if delivery_lng else None
        except (ValueError, TypeError):
            delivery_lat = None
            delivery_lng = None

        # Validate stock again before placing
        try:
            order_ref = _generate_order_ref()
            order = Order(
                order_ref=order_ref,
                user_id=current_user.id,
                rdc_id=primary_rdc_id,
                status='Pending',
                total_amount=total,
                delivery_address=delivery_address or None,
                delivery_lat=delivery_lat,
                delivery_lng=delivery_lng,
                notes=notes or None,
            )
            db.session.add(order)
            db.session.flush()

            for item in items:
                _deduct_stock(
                    item['product'].product_id,
                    item['rdc'].rdc_id,
                    item['quantity'],
                    order.order_id,
                    reason=f"Order {order_ref}",
                )
                order_item = OrderItem(
                    order_id=order.order_id,
                    product_id=item['product'].product_id,
                    quantity=item['quantity'],
                    unit_price=item['unit_price'],
                    line_total=item['line_total'],
                )
                db.session.add(order_item)
            
            # Automatically create invoice for the order
            invoice = Invoice(
                invoice_number=_generate_invoice_number(),
                customer_id=current_user.id,
                total_amount=total,
                balance_due=total,
                notes=f"Invoice for Order {order_ref}",
                created_by=current_user.id,
            )
            db.session.add(invoice)
            db.session.flush()
            
            # Create invoice line items from order items
            for item in items:
                invoice_item = InvoiceItem(
                    invoice_id=invoice.invoice_id,
                    product_id=item['product'].product_id,
                    description=item['product'].name,
                    quantity=item['quantity'],
                    unit_price=item['unit_price'],
                    subtotal=item['line_total'],
                )
                db.session.add(invoice_item)
            
            # Only remove selected items from cart, keep unselected items
            full_cart = _get_cart()
            if selected_items:
                try:
                    import json
                    selected_keys = json.loads(selected_items)
                    remaining_cart = {k: v for k, v in full_cart.items() if k not in selected_keys}
                    _set_cart(remaining_cart)
                except (json.JSONDecodeError, TypeError):
                    _set_cart({})
            else:
                _set_cart({})
            db.session.commit()
            flash(f'Order {order_ref} placed successfully! Invoice {invoice.invoice_number} has been created. Total: Rs {total:,.2f}', 'success')
            return redirect(url_for('invoices.view_invoice', invoice_id=invoice.invoice_id))

        except ValueError as e:
            db.session.rollback()
            flash(str(e), 'danger')
        except Exception as e:
            db.session.rollback()
            flash(f'Error placing order: {str(e)}', 'danger')

    return render_template(
        'orders/checkout.html',
        items=items,
        total=total,
        primary_rdc=RDC.query.get(primary_rdc_id),
        cart_empty=False,
        api_key=GOOGLE_MAPS_API_KEY,
    )


# ---------------------------------------------------------------------------
# 4. ORDER HISTORY
# ---------------------------------------------------------------------------

@orders.route('/orders/history')
@login_required
@role_required('Admin', 'Customer', 'RDC_Staff', 'Manager')
def order_history():
    """View order history."""
    status_filter = request.args.get('status', '')
    search = request.args.get('search', '').strip()

    query = Order.query
    if current_user.role.role_name == 'Customer':
        query = query.filter_by(user_id=current_user.id)
    elif current_user.rdc_id and current_user.role.role_name in ('RDC_Staff', 'Manager'):
        query = query.filter_by(rdc_id=current_user.rdc_id)

    if status_filter:
        query = query.filter_by(status=status_filter)
    if search:
        query = query.filter(
            db.or_(
                Order.order_ref.ilike(f'%{search}%'),
                Order.delivery_address.ilike(f'%{search}%'),
            )
        )

    orders_list = query.order_by(Order.created_at.desc()).all()

    return render_template(
        'orders/order_history.html',
        orders=orders_list,
        selected_status=status_filter,
        search_term=search,
    )


@orders.route('/orders/history/<int:order_id>')
@login_required
@role_required('Admin', 'Customer', 'RDC_Staff', 'Manager')
def order_detail(order_id):
    """View single order details."""
    order = Order.query.get_or_404(order_id)

    # Access control
    if current_user.role.role_name == 'Customer' and order.user_id != current_user.id:
        from flask import abort
        abort(403)
    if current_user.role.role_name in ('RDC_Staff', 'Manager') and current_user.rdc_id and order.rdc_id != current_user.rdc_id:
        from flask import abort
        abort(403)

    return render_template('orders/order_detail.html', order=order)