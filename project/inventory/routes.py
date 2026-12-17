import uuid
from functools import wraps
from datetime import datetime

from flask import (
    Blueprint, render_template, redirect, url_for, flash,
    request, jsonify, abort
)
from flask_login import login_required, current_user

from project.models import (
    db, RDC, Category, Product, Inventory,
    StockMovement, StockTransfer, StockAlert, Notification, User, Role
)

inventory = Blueprint('inventory', __name__)

INVENTORY_ROLES = {'Admin', 'Manager', 'RDC_Staff'}


def role_required(*roles):
    """Server-side RBAC decorator restricting access to named roles."""
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if current_user.role.role_name not in roles:
                abort(403)
            return f(*args, **kwargs)
        return wrapper
    return decorator


def _generate_transfer_ref():
    return f"TRF-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"


def _send_notification(user_ids, title, message, notification_type, reference_id=None):
    """Create notifications for multiple users"""
    for user_id in user_ids:
        notification = Notification(
            user_id=user_id,
            title=title,
            message=message,
            notification_type=notification_type,
            reference_id=reference_id
        )
        db.session.add(notification)


def _notify_low_stock(inventory_item):
    """Send notifications to Admin and RDC Staff when stock is low"""
    # Get Admin users
    admin_users = User.query.join(Role).filter(Role.role_name == 'Admin').all()
    # Get RDC Staff users (for the specific RDC)
    rdc_staff = User.query.filter(
        User.rdc_id == inventory_item.rdc_id,
        User.role_id.in_(
            db.session.query(Role.role_id).filter(Role.role_name.in_(['RDC_Staff', 'Manager']))
        )
    ).all()
    
    # Combine unique user IDs
    user_ids = list(set([u.id for u in admin_users + rdc_staff]))
    
    if user_ids:
        title = "Low Stock Alert"
        message = f"{inventory_item.product.name} at {inventory_item.rdc.name} is low. Only {inventory_item.quantity} remaining (reorder level: {inventory_item.reorder_level})"
        _send_notification(user_ids, title, message, 'LOW_STOCK', inventory_item.inventory_id)


def _record_movement(inventory_item, movement_type, qty_change, reason=None,
                     ref_type=None, ref_id=None):
    """Create a StockMovement audit record and check for low-stock alerts."""
    before = inventory_item.quantity
    inventory_item.quantity += qty_change
    if inventory_item.quantity < 0:
        raise ValueError(
            f"Insufficient stock. Available: {before}, requested change: {qty_change}"
        )

    movement = StockMovement(
        inventory_id=inventory_item.inventory_id,
        movement_type=movement_type,
        quantity_change=qty_change,
        quantity_before=before,
        quantity_after=inventory_item.quantity,
        reference_type=ref_type,
        reference_id=ref_id,
        reason=reason,
        performed_by=current_user.id,
    )
    db.session.add(movement)

    if inventory_item.is_low_stock:
        existing = StockAlert.query.filter_by(
            inventory_id=inventory_item.inventory_id,
            is_resolved=False
        ).first()
        if not existing:
            alert = StockAlert(
                inventory_id=inventory_item.inventory_id,
                alert_type='LOW_STOCK',
                message=(
                    f"Low stock: {inventory_item.product.name} at "
                    f"{inventory_item.rdc.name} — {inventory_item.quantity} "
                    f"remaining (reorder level: {inventory_item.reorder_level})"
                ),
            )
            db.session.add(alert)
            # Send notifications to Admin and RDC Staff
            _notify_low_stock(inventory_item)
    else:
        StockAlert.query.filter_by(
            inventory_id=inventory_item.inventory_id,
            is_resolved=False
        ).update({'is_resolved': True, 'resolved_at': datetime.utcnow()})

    return movement


# ───────────────────────────── VIEW INVENTORY ─────────────────────────────

@inventory.route('/inventory')
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff')
def view_inventory():
    rdcs = RDC.query.filter_by(is_active=True).order_by(RDC.name).all()
    categories = Category.query.order_by(Category.name).all()
    products = Product.query.filter_by(is_active=True).order_by(Product.name).all()

    rdc_id = request.args.get('rdc_id', type=int)
    category_id = request.args.get('category_id', type=int)
    search = request.args.get('search', '').strip()
    low_stock_only = request.args.get('low_stock', '') == '1'

    query = (
        db.session.query(Inventory)
        .join(Product)
        .join(RDC)
        .join(Category, Product.category_id == Category.category_id)
    )

    if rdc_id:
        query = query.filter(Inventory.rdc_id == rdc_id)
    elif current_user.role.role_name == 'RDC_Staff' and current_user.rdc_id:
        query = query.filter(Inventory.rdc_id == current_user.rdc_id)

    if category_id:
        query = query.filter(Product.category_id == category_id)
    if search:
        query = query.filter(
            db.or_(
                Product.name.ilike(f'%{search}%'),
                Product.sku.ilike(f'%{search}%'),
            )
        )
    if low_stock_only:
        query = query.filter(Inventory.quantity <= Inventory.reorder_level)

    items = query.order_by(RDC.name, Product.name).all()

    alert_count = StockAlert.query.filter_by(is_resolved=False).count()
    active_alerts = (
        StockAlert.query
        .filter_by(is_resolved=False)
        .order_by(StockAlert.created_at.desc())
        .limit(20)
        .all()
    )

    total_value = sum(
        float(i.product.unit_price) * i.quantity for i in items
    )

    return render_template(
        'inventory/view_inventory.html',
        items=items,
        rdcs=rdcs,
        categories=categories,
        products=products,
        selected_rdc=rdc_id,
        selected_category=category_id,
        search_term=search,
        low_stock_only=low_stock_only,
        alert_count=alert_count,
        active_alerts=active_alerts,
        total_value=total_value,
    )


# ─────────────────────────────── ADD STOCK ────────────────────────────────

@inventory.route('/inventory/add-stock', methods=['GET'])
@login_required
@role_required('Admin', 'RDC_Staff')
def add_stock_page():
    rdcs = RDC.query.filter_by(is_active=True).order_by(RDC.name).all()
    categories = Category.query.order_by(Category.name).all()
    products = Product.query.filter_by(is_active=True).order_by(Product.name).all()

    recent_movements = (
        StockMovement.query
        .filter(StockMovement.movement_type.in_(['IN', 'OUT', 'ADJUSTMENT']))
        .order_by(StockMovement.created_at.desc())
        .limit(20)
        .all()
    )

    return render_template(
        'inventory/add_stock.html',
        rdcs=rdcs,
        categories=categories,
        products=products,
        recent_movements=recent_movements,
    )


@inventory.route('/inventory/add-stock', methods=['POST'])
@login_required
@role_required('Admin', 'RDC_Staff')
def add_stock():
    product_id = request.form.get('product_id', type=int)
    rdc_id = request.form.get('rdc_id', type=int)
    quantity = request.form.get('quantity', type=int)
    movement_type = request.form.get('movement_type', 'IN')
    reason = request.form.get('reason', '').strip()
    reorder_level = request.form.get('reorder_level', type=int)

    if not all([product_id, rdc_id, quantity]):
        flash('Product, RDC, and quantity are required.', 'danger')
        return redirect(url_for('inventory.add_stock_page'))

    if quantity <= 0:
        flash('Quantity must be a positive number.', 'danger')
        return redirect(url_for('inventory.add_stock_page'))

    if movement_type not in ('IN', 'OUT', 'ADJUSTMENT'):
        flash('Invalid movement type.', 'danger')
        return redirect(url_for('inventory.add_stock_page'))

    inv = Inventory.query.filter_by(product_id=product_id, rdc_id=rdc_id).first()
    if not inv:
        inv = Inventory(
            product_id=product_id,
            rdc_id=rdc_id,
            quantity=0,
            reorder_level=reorder_level or 10,
        )
        db.session.add(inv)
        db.session.flush()

    if reorder_level is not None and reorder_level >= 0:
        inv.reorder_level = reorder_level

    qty_change = quantity if movement_type == 'IN' else -quantity

    try:
        _record_movement(inv, movement_type, qty_change, reason=reason, ref_type='manual')
        db.session.commit()
        flash(
            f'Stock {"added" if movement_type == "IN" else "removed"} successfully. '
            f'New quantity: {inv.quantity}',
            'success'
        )
    except ValueError as e:
        db.session.rollback()
        flash(str(e), 'danger')
    except Exception:
        db.session.rollback()
        flash('An error occurred while updating stock.', 'danger')

    return redirect(url_for('inventory.add_stock_page'))


# ─────────────────────────── STOCK TRANSFERS ──────────────────────────────

@inventory.route('/inventory/transfers')
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff')
def stock_transfers():
    rdcs = RDC.query.filter_by(is_active=True).order_by(RDC.name).all()
    products = Product.query.filter_by(is_active=True).order_by(Product.name).all()

    status_filter = request.args.get('status', '')
    query = StockTransfer.query

    if status_filter:
        query = query.filter_by(status=status_filter)

    if current_user.role.role_name == 'RDC_Staff' and current_user.rdc_id:
        query = query.filter(
            db.or_(
                StockTransfer.source_rdc_id == current_user.rdc_id,
                StockTransfer.destination_rdc_id == current_user.rdc_id,
            )
        )

    transfers = query.order_by(StockTransfer.created_at.desc()).all()

    return render_template(
        'inventory/stock_transfers.html',
        transfers=transfers,
        rdcs=rdcs,
        products=products,
        selected_status=status_filter,
    )


@inventory.route('/inventory/transfers/create', methods=['POST'])
@login_required
@role_required('Admin', 'RDC_Staff')
def create_transfer():
    product_id = request.form.get('product_id', type=int)
    source_rdc_id = request.form.get('source_rdc_id', type=int)
    destination_rdc_id = request.form.get('destination_rdc_id', type=int)
    quantity = request.form.get('quantity', type=int)
    notes = request.form.get('notes', '').strip()

    if not all([product_id, source_rdc_id, destination_rdc_id, quantity]):
        flash('All fields are required.', 'danger')
        return redirect(url_for('inventory.stock_transfers'))

    if source_rdc_id == destination_rdc_id:
        flash('Source and destination RDC cannot be the same.', 'danger')
        return redirect(url_for('inventory.stock_transfers'))

    if quantity <= 0:
        flash('Transfer quantity must be positive.', 'danger')
        return redirect(url_for('inventory.stock_transfers'))

    source_inv = Inventory.query.filter_by(
        product_id=product_id, rdc_id=source_rdc_id
    ).first()
    if not source_inv or source_inv.quantity < quantity:
        available = source_inv.quantity if source_inv else 0
        flash(
            f'Insufficient stock at source RDC. Available: {available}',
            'danger'
        )
        return redirect(url_for('inventory.stock_transfers'))

    transfer = StockTransfer(
        transfer_ref=_generate_transfer_ref(),
        product_id=product_id,
        source_rdc_id=source_rdc_id,
        destination_rdc_id=destination_rdc_id,
        quantity=quantity,
        notes=notes,
        requested_by=current_user.id,
    )
    db.session.add(transfer)
    db.session.commit()

    flash(f'Transfer {transfer.transfer_ref} created and pending approval.', 'success')
    return redirect(url_for('inventory.stock_transfers'))


@inventory.route('/inventory/transfers/<int:transfer_id>/approve', methods=['POST'])
@login_required
@role_required('Admin', 'Manager')
def approve_transfer(transfer_id):
    transfer = StockTransfer.query.get_or_404(transfer_id)
    if transfer.status != 'Pending':
        flash('Only pending transfers can be approved.', 'warning')
        return redirect(url_for('inventory.stock_transfers'))

    source_inv = Inventory.query.filter_by(
        product_id=transfer.product_id, rdc_id=transfer.source_rdc_id
    ).first()
    if not source_inv or source_inv.quantity < transfer.quantity:
        flash('Insufficient stock at source RDC. Cannot approve.', 'danger')
        return redirect(url_for('inventory.stock_transfers'))

    transfer.status = 'Approved'
    transfer.approved_by = current_user.id
    transfer.approved_at = datetime.utcnow()
    db.session.commit()

    flash(f'Transfer {transfer.transfer_ref} approved.', 'success')
    return redirect(url_for('inventory.stock_transfers'))


@inventory.route('/inventory/transfers/<int:transfer_id>/reject', methods=['POST'])
@login_required
@role_required('Admin', 'Manager')
def reject_transfer(transfer_id):
    transfer = StockTransfer.query.get_or_404(transfer_id)
    if transfer.status != 'Pending':
        flash('Only pending transfers can be rejected.', 'warning')
        return redirect(url_for('inventory.stock_transfers'))

    transfer.status = 'Rejected'
    transfer.rejection_reason = request.form.get('rejection_reason', '')
    transfer.approved_by = current_user.id
    transfer.approved_at = datetime.utcnow()
    db.session.commit()

    flash(f'Transfer {transfer.transfer_ref} rejected.', 'info')
    return redirect(url_for('inventory.stock_transfers'))


@inventory.route('/inventory/transfers/<int:transfer_id>/ship', methods=['POST'])
@login_required
@role_required('Admin', 'RDC_Staff')
def ship_transfer(transfer_id):
    transfer = StockTransfer.query.get_or_404(transfer_id)
    if transfer.status != 'Approved':
        flash('Only approved transfers can be shipped.', 'warning')
        return redirect(url_for('inventory.stock_transfers'))

    source_inv = Inventory.query.filter_by(
        product_id=transfer.product_id, rdc_id=transfer.source_rdc_id
    ).first()
    if not source_inv or source_inv.quantity < transfer.quantity:
        flash('Insufficient stock at source RDC. Cannot ship.', 'danger')
        return redirect(url_for('inventory.stock_transfers'))

    try:
        _record_movement(
            source_inv, 'TRANSFER_OUT', -transfer.quantity,
            reason=f'Transfer {transfer.transfer_ref} shipped to {transfer.destination_rdc.name}',
            ref_type='transfer', ref_id=transfer.transfer_id,
        )
        transfer.status = 'In Transit'
        transfer.shipped_at = datetime.utcnow()
        db.session.commit()
        flash(f'Transfer {transfer.transfer_ref} shipped. Stock deducted from source.', 'success')
    except ValueError as e:
        db.session.rollback()
        flash(str(e), 'danger')

    return redirect(url_for('inventory.stock_transfers'))


@inventory.route('/inventory/transfers/<int:transfer_id>/complete', methods=['POST'])
@login_required
@role_required('Admin', 'RDC_Staff')
def complete_transfer(transfer_id):
    transfer = StockTransfer.query.get_or_404(transfer_id)
    if transfer.status != 'In Transit':
        flash('Only in-transit transfers can be completed.', 'warning')
        return redirect(url_for('inventory.stock_transfers'))

    dest_inv = Inventory.query.filter_by(
        product_id=transfer.product_id, rdc_id=transfer.destination_rdc_id
    ).first()
    if not dest_inv:
        dest_inv = Inventory(
            product_id=transfer.product_id,
            rdc_id=transfer.destination_rdc_id,
            quantity=0,
            reorder_level=10,
        )
        db.session.add(dest_inv)
        db.session.flush()

    _record_movement(
        dest_inv, 'TRANSFER_IN', transfer.quantity,
        reason=f'Transfer {transfer.transfer_ref} received from {transfer.source_rdc.name}',
        ref_type='transfer', ref_id=transfer.transfer_id,
    )
    transfer.status = 'Completed'
    transfer.completed_by = current_user.id
    transfer.completed_at = datetime.utcnow()
    db.session.commit()

    flash(
        f'Transfer {transfer.transfer_ref} completed. '
        f'Stock added to {transfer.destination_rdc.name}.',
        'success'
    )
    return redirect(url_for('inventory.stock_transfers'))


@inventory.route('/inventory/transfers/<int:transfer_id>/cancel', methods=['POST'])
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff')
def cancel_transfer(transfer_id):
    transfer = StockTransfer.query.get_or_404(transfer_id)
    if transfer.status not in ('Pending', 'Approved'):
        flash('Only pending or approved transfers can be cancelled.', 'warning')
        return redirect(url_for('inventory.stock_transfers'))

    transfer.status = 'Cancelled'
    db.session.commit()

    flash(f'Transfer {transfer.transfer_ref} cancelled.', 'info')
    return redirect(url_for('inventory.stock_transfers'))


# ──────────────────────── JSON API ENDPOINTS ──────────────────────────────

@inventory.route('/api/inventory/stock-level')
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff')
def api_stock_level():
    """Real-time stock level lookup for a product at an RDC."""
    product_id = request.args.get('product_id', type=int)
    rdc_id = request.args.get('rdc_id', type=int)

    if not product_id or not rdc_id:
        return jsonify({'error': 'product_id and rdc_id are required'}), 400

    inv = Inventory.query.filter_by(product_id=product_id, rdc_id=rdc_id).first()
    if inv:
        return jsonify({
            'quantity': inv.quantity,
            'reorder_level': inv.reorder_level,
            'is_low_stock': inv.is_low_stock,
            'last_updated': inv.last_updated.isoformat() if inv.last_updated else None,
        })
    return jsonify({'quantity': 0, 'reorder_level': 10, 'is_low_stock': False, 'last_updated': None})


@inventory.route('/api/inventory/alerts')
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff')
def api_alerts():
    alerts = (
        StockAlert.query
        .filter_by(is_resolved=False)
        .order_by(StockAlert.created_at.desc())
        .limit(50)
        .all()
    )
    return jsonify([{
        'alert_id': a.alert_id,
        'message': a.message,
        'created_at': a.created_at.isoformat(),
        'product': a.inventory.product.name,
        'rdc': a.inventory.rdc.name,
        'quantity': a.inventory.quantity,
        'reorder_level': a.inventory.reorder_level,
    } for a in alerts])


@inventory.route('/api/inventory/movement-log')
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff')
def api_movement_log():
    inventory_id = request.args.get('inventory_id', type=int)
    limit = request.args.get('limit', 20, type=int)

    query = StockMovement.query
    if inventory_id:
        query = query.filter_by(inventory_id=inventory_id)

    movements = query.order_by(StockMovement.created_at.desc()).limit(limit).all()
    return jsonify([{
        'movement_id': m.movement_id,
        'type': m.movement_type,
        'quantity_change': m.quantity_change,
        'quantity_before': m.quantity_before,
        'quantity_after': m.quantity_after,
        'reason': m.reason,
        'performed_by': m.user.full_name,
        'created_at': m.created_at.isoformat(),
    } for m in movements])


# ──────────────── PRODUCT & RDC MANAGEMENT (Admin) ────────────────────────

@inventory.route('/inventory/products/add', methods=['POST'])
@login_required
@role_required('Admin')
def add_product():
    sku = request.form.get('sku', '').strip()
    name = request.form.get('name', '').strip()
    category_id = request.form.get('category_id', type=int)
    unit_price = request.form.get('unit_price', type=float)
    unit_of_measure = request.form.get('unit_of_measure', 'units').strip()
    description = request.form.get('description', '').strip()

    if not all([sku, name, category_id]):
        flash('SKU, name, and category are required.', 'danger')
        return redirect(url_for('inventory.view_inventory'))

    if Product.query.filter_by(sku=sku).first():
        flash(f'A product with SKU "{sku}" already exists.', 'danger')
        return redirect(url_for('inventory.view_inventory'))

    product = Product(
        sku=sku, name=name, description=description,
        category_id=category_id,
        unit_price=unit_price or 0,
        unit_of_measure=unit_of_measure,
    )
    db.session.add(product)
    db.session.commit()

    flash(f'Product "{name}" added.', 'success')
    return redirect(url_for('inventory.view_inventory'))


@inventory.route('/inventory/categories/add', methods=['POST'])
@login_required
@role_required('Admin')
def add_category():
    name = request.form.get('name', '').strip()
    description = request.form.get('description', '').strip()

    if not name:
        flash('Category name is required.', 'danger')
        return redirect(url_for('inventory.view_inventory'))

    if Category.query.filter_by(name=name).first():
        flash(f'Category "{name}" already exists.', 'danger')
        return redirect(url_for('inventory.view_inventory'))

    db.session.add(Category(name=name, description=description))
    db.session.commit()

    flash(f'Category "{name}" added.', 'success')
    return redirect(url_for('inventory.view_inventory'))


@inventory.route('/inventory/rdcs/add', methods=['POST'])
@login_required
@role_required('Admin')
def add_rdc():
    name = request.form.get('name', '').strip()
    location = request.form.get('location', '').strip()
    contact_phone = request.form.get('contact_phone', '').strip()
    contact_email = request.form.get('contact_email', '').strip()

    if not all([name, location]):
        flash('RDC name and location are required.', 'danger')
        return redirect(url_for('inventory.view_inventory'))

    if RDC.query.filter_by(name=name).first():
        flash(f'RDC "{name}" already exists.', 'danger')
        return redirect(url_for('inventory.view_inventory'))

    db.session.add(RDC(
        name=name, location=location,
        contact_phone=contact_phone, contact_email=contact_email,
    ))
    db.session.commit()

    flash(f'RDC "{name}" added.', 'success')
    return redirect(url_for('inventory.view_inventory'))


@inventory.route('/inventory/rdcs/<int:rdc_id>/edit', methods=['POST'])
@login_required
@role_required('Admin')
def edit_rdc(rdc_id):
    rdc = RDC.query.get_or_404(rdc_id)
    name = request.form.get('name', '').strip()
    location = request.form.get('location', '').strip()
    contact_phone = request.form.get('contact_phone', '').strip()
    contact_email = request.form.get('contact_email', '').strip()
    is_active = request.form.get('is_active') == 'on'

    if not all([name, location]):
        flash('RDC name and location are required.', 'danger')
        return redirect(url_for('inventory.view_inventory'))

    # Check for duplicate name (excluding current rdc)
    existing = RDC.query.filter(RDC.name == name, RDC.rdc_id != rdc_id).first()
    if existing:
        flash(f'An RDC with name "{name}" already exists.', 'danger')
        return redirect(url_for('inventory.view_inventory'))

    rdc.name = name
    rdc.location = location
    rdc.contact_phone = contact_phone
    rdc.contact_email = contact_email
    rdc.is_active = is_active
    db.session.commit()

    flash(f'RDC "{name}" updated.', 'success')
    return redirect(url_for('inventory.view_inventory'))


@inventory.route('/inventory/rdcs/<int:rdc_id>/delete', methods=['POST'])
@login_required
@role_required('Admin')
def delete_rdc(rdc_id):
    rdc = RDC.query.get_or_404(rdc_id)
    
    # Check if RDC has inventory
    if Inventory.query.filter_by(rdc_id=rdc_id).first():
        flash(f'Cannot delete RDC "{rdc.name}" because it has inventory. Please remove or transfer inventory first.', 'danger')
        return redirect(url_for('inventory.view_inventory'))
    
    # Check if RDC has users
    if rdc.staff_members:
        flash(f'Cannot delete RDC "{rdc.name}" because it has users assigned. Please reassign users first.', 'danger')
        return redirect(url_for('inventory.view_inventory'))
    
    rdc_name = rdc.name
    db.session.delete(rdc)
    db.session.commit()

    flash(f'RDC "{rdc_name}" deleted.', 'success')
    return redirect(url_for('inventory.view_inventory'))


@inventory.route('/inventory/categories/<int:category_id>/edit', methods=['POST'])
@login_required
@role_required('Admin')
def edit_category(category_id):
    category = Category.query.get_or_404(category_id)
    name = request.form.get('name', '').strip()
    description = request.form.get('description', '').strip()

    if not name:
        flash('Category name is required.', 'danger')
        return redirect(url_for('inventory.view_inventory'))

    # Check for duplicate name (excluding current category)
    existing = Category.query.filter(Category.name == name, Category.category_id != category_id).first()
    if existing:
        flash(f'Category "{name}" already exists.', 'danger')
        return redirect(url_for('inventory.view_inventory'))

    category.name = name
    category.description = description
    db.session.commit()

    flash(f'Category "{name}" updated.', 'success')
    return redirect(url_for('inventory.view_inventory'))


@inventory.route('/inventory/categories/<int:category_id>/delete', methods=['POST'])
@login_required
@role_required('Admin')
def delete_category(category_id):
    category = Category.query.get_or_404(category_id)
    
    # Check if category has products
    if Product.query.filter_by(category_id=category_id).first():
        flash(f'Cannot delete category "{category.name}" because it has products. Please delete or reassign products first.', 'danger')
        return redirect(url_for('inventory.view_inventory'))
    
    category_name = category.name
    db.session.delete(category)
    db.session.commit()

    flash(f'Category "{category_name}" deleted.', 'success')
    return redirect(url_for('inventory.view_inventory'))


@inventory.route('/inventory/products/<int:product_id>/edit', methods=['POST'])
@login_required
@role_required('Admin')
def edit_product(product_id):
    product = Product.query.get_or_404(product_id)
    sku = request.form.get('sku', '').strip()
    name = request.form.get('name', '').strip()
    category_id = request.form.get('category_id', type=int)
    unit_price = request.form.get('unit_price', type=float)
    unit_of_measure = request.form.get('unit_of_measure', 'units').strip()
    description = request.form.get('description', '').strip()
    is_active = request.form.get('is_active') == 'on'

    if not all([sku, name, category_id]):
        flash('SKU, name, and category are required.', 'danger')
        return redirect(url_for('inventory.view_inventory'))

    # Check for duplicate SKU (excluding current product)
    existing = Product.query.filter(Product.sku == sku, Product.product_id != product_id).first()
    if existing:
        flash(f'A product with SKU "{sku}" already exists.', 'danger')
        return redirect(url_for('inventory.view_inventory'))

    product.sku = sku
    product.name = name
    product.category_id = category_id
    product.unit_price = unit_price or 0
    product.unit_of_measure = unit_of_measure
    product.description = description
    product.is_active = is_active
    db.session.commit()

    flash(f'Product "{name}" updated.', 'success')
    return redirect(url_for('inventory.view_inventory'))


@inventory.route('/inventory/products/<int:product_id>/delete', methods=['POST'])
@login_required
@role_required('Admin')
def delete_product(product_id):
    product = Product.query.get_or_404(product_id)
    
    # Check if product has inventory
    if Inventory.query.filter_by(product_id=product_id).first():
        flash(f'Cannot delete product "{product.name}" because it has inventory. Please remove or transfer inventory first.', 'danger')
        return redirect(url_for('inventory.view_inventory'))
    
    # Check if product has stock transfers
    if StockTransfer.query.filter_by(product_id=product_id).first():
        flash(f'Cannot delete product "{product.name}" because it has stock transfers. Please delete transfers first.', 'danger')
        return redirect(url_for('inventory.view_inventory'))
    
    product_name = product.name
    db.session.delete(product)
    db.session.commit()

    flash(f'Product "{product_name}" deleted.', 'success')
    return redirect(url_for('inventory.view_inventory'))
