import uuid
from decimal import Decimal, InvalidOperation
from functools import wraps
from datetime import datetime

from flask import (
    Blueprint, render_template, redirect, url_for, flash,
    request, jsonify, abort
)
from flask_login import login_required, current_user

from project.models import (
    db, User, Customer, Invoice, InvoiceItem, Product, PaymentAuditLog
)

invoices = Blueprint('invoices', __name__)

INVOICE_STATUSES = ['Pending', 'Partial', 'Paid', 'Overdue', 'Cancelled']


def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if current_user.role.role_name not in roles:
                abort(403)
            return f(*args, **kwargs)
        return wrapper
    return decorator


def _generate_invoice_number():
    return f"INV-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"


def _log_audit(action, details, invoice_id=None):
    log = PaymentAuditLog(
        invoice_id=invoice_id,
        action=action,
        details=details,
        performed_by=current_user.id,
    )
    db.session.add(log)


# ───────────────────────── INVOICE LIST ───────────────────────────────

@invoices.route('/invoices')
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff', 'Customer')
def invoice_list():
    query = Invoice.query

    if current_user.role.role_name == 'Customer':
        query = query.filter_by(customer_id=current_user.id)

    status_filter = request.args.get('status', '').strip()
    search = request.args.get('search', '').strip()
    date_from = request.args.get('date_from', '').strip()
    date_to = request.args.get('date_to', '').strip()

    if status_filter:
        query = query.filter(Invoice.status == status_filter)
    if search:
        query = query.filter(
            db.or_(
                Invoice.invoice_number.ilike(f'%{search}%'),
                Invoice.customer.has(User.full_name.ilike(f'%{search}%')),
            )
        )
    if date_from:
        try:
            dt_from = datetime.strptime(date_from, '%Y-%m-%d')
            query = query.filter(Invoice.created_at >= dt_from)
        except ValueError:
            pass
    if date_to:
        try:
            dt_to = datetime.strptime(date_to, '%Y-%m-%d').replace(hour=23, minute=59, second=59)
            query = query.filter(Invoice.created_at <= dt_to)
        except ValueError:
            pass

    all_invoices = query.order_by(Invoice.created_at.desc()).all()

    total_amount = sum(float(inv.total_amount) for inv in all_invoices)
    total_paid = sum(float(inv.amount_paid) for inv in all_invoices)
    total_outstanding = sum(float(inv.balance_due) for inv in all_invoices if inv.status not in ('Paid', 'Cancelled'))

    customers = []
    products = []
    if current_user.role.role_name in ('Admin', 'Manager', 'RDC_Staff'):
        customers = Customer.query.join(User).order_by(User.full_name).all()
        products = Product.query.filter_by(is_active=True).order_by(Product.name).all()

    return render_template(
        'invoices/invoice_list.html',
        invoices=all_invoices,
        customers=customers,
        products=products,
        invoice_statuses=INVOICE_STATUSES,
        selected_status=status_filter,
        search_term=search,
        date_from=date_from,
        date_to=date_to,
        total_amount=total_amount,
        total_paid=total_paid,
        total_outstanding=total_outstanding,
    )


# ───────────────────────── CREATE INVOICE ─────────────────────────────

@invoices.route('/invoices/create', methods=['POST'])
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff')
def create_invoice():
    customer_id = request.form.get('customer_id', type=int)
    print("Customer ID from form:", customer_id)
    due_date_str = request.form.get('due_date', '').strip()
    notes = request.form.get('notes', '').strip()

    descriptions = request.form.getlist('item_description[]')
    quantities = request.form.getlist('item_quantity[]')
    unit_prices = request.form.getlist('item_unit_price[]')
    product_ids = request.form.getlist('item_product_id[]')

    if not customer_id:
        flash('Please select a customer.', 'danger')
        return redirect(url_for('invoices.invoice_list'))

    if not descriptions or not any(d.strip() for d in descriptions):
        flash('Please add at least one line item.', 'danger')
        return redirect(url_for('invoices.invoice_list'))

    due_date = None
    if due_date_str:
        try:
            due_date = datetime.strptime(due_date_str, '%Y-%m-%d').date()
        except ValueError:
            flash('Invalid due date format.', 'danger')
            return redirect(url_for('invoices.invoice_list'))

    invoice = Invoice(
        invoice_number=_generate_invoice_number(),
        customer_id=customer_id,
        total_amount=Decimal('0.00'),
        balance_due=Decimal('0.00'),
        due_date=due_date,
        notes=notes,
        created_by=current_user.id,
    )
    db.session.add(invoice)
    db.session.flush()

    grand_total = Decimal('0.00')
    for i, desc in enumerate(descriptions):
        desc = desc.strip()
        if not desc:
            continue
        try:
            qty = int(quantities[i])
            price = Decimal(unit_prices[i])
            if qty <= 0 or price < 0:
                raise ValueError
        except (ValueError, IndexError, InvalidOperation):
            db.session.rollback()
            flash(f'Invalid quantity or price for item "{desc}".', 'danger')
            return redirect(url_for('invoices.invoice_list'))

        subtotal = price * qty
        grand_total += subtotal

        prod_id = None
        if i < len(product_ids) and product_ids[i]:
            try:
                prod_id = int(product_ids[i])
            except ValueError:
                prod_id = None

        item = InvoiceItem(
            invoice_id=invoice.invoice_id,
            product_id=prod_id,
            description=desc,
            quantity=qty,
            unit_price=price,
            subtotal=subtotal,
        )
        db.session.add(item)

    if grand_total <= 0:
        db.session.rollback()
        flash('Invoice total must be greater than zero.', 'danger')
        return redirect(url_for('invoices.invoice_list'))

    invoice.total_amount = grand_total
    invoice.balance_due = grand_total

    _log_audit(
        'INVOICE_CREATED',
        f'Invoice {invoice.invoice_number} created for ${grand_total:,.2f}',
        invoice_id=invoice.invoice_id,
    )
    db.session.commit()

    flash(f'Invoice {invoice.invoice_number} created successfully.', 'success')
    return redirect(url_for('invoices.invoice_list'))


# ───────────────────────── VIEW INVOICE ───────────────────────────────

@invoices.route('/invoices/<int:invoice_id>')
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff', 'Customer')
def view_invoice(invoice_id):
    invoice = Invoice.query.get_or_404(invoice_id)

    if current_user.role.role_name == 'Customer' and invoice.customer_id != current_user.id:
        abort(403)

    return render_template('invoices/view_invoice.html', invoice=invoice)


# ───────────────────────── CANCEL INVOICE ─────────────────────────────

@invoices.route('/invoices/<int:invoice_id>/cancel', methods=['POST'])
@login_required
@role_required('Admin', 'Manager')
def cancel_invoice(invoice_id):
    invoice = Invoice.query.get_or_404(invoice_id)

    if invoice.status == 'Paid':
        flash('Cannot cancel a fully paid invoice.', 'warning')
        return redirect(url_for('invoices.invoice_list'))

    if invoice.amount_paid > 0:
        flash('Cannot cancel an invoice with existing payments. Refund payments first.', 'warning')
        return redirect(url_for('invoices.invoice_list'))

    invoice.status = 'Cancelled'
    _log_audit(
        'INVOICE_CANCELLED',
        f'Invoice {invoice.invoice_number} cancelled',
        invoice_id=invoice.invoice_id,
    )
    db.session.commit()

    flash(f'Invoice {invoice.invoice_number} has been cancelled.', 'info')
    return redirect(url_for('invoices.invoice_list'))


# ──────────────────────── JSON API ENDPOINTS ──────────────────────────

@invoices.route('/api/invoices/<int:invoice_id>')
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff', 'Customer')
def api_invoice_detail(invoice_id):
    invoice = Invoice.query.get(invoice_id)
    if not invoice:
        return jsonify({'error': 'Invoice not found'}), 404

    if current_user.role.role_name == 'Customer' and invoice.customer_id != current_user.id:
        return jsonify({'error': 'Unauthorized'}), 403

    return jsonify({
        'invoice_id': invoice.invoice_id,
        'invoice_number': invoice.invoice_number,
        'customer_name': invoice.customer.full_name,
        'total_amount': float(invoice.total_amount),
        'amount_paid': float(invoice.amount_paid),
        'balance_due': float(invoice.balance_due),
        'status': invoice.status,
        'due_date': invoice.due_date.isoformat() if invoice.due_date else None,
        'created_at': invoice.created_at.isoformat(),
        'items': [{
            'description': item.description,
            'quantity': item.quantity,
            'unit_price': float(item.unit_price),
            'subtotal': float(item.subtotal),
        } for item in invoice.items],
    })


@invoices.route('/api/products/search')
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff')
def api_product_search():
    q = request.args.get('q', '').strip()
    products = Product.query.filter(
        Product.is_active == True,
        db.or_(
            Product.name.ilike(f'%{q}%'),
            Product.sku.ilike(f'%{q}%'),
        )
    ).limit(20).all()

    return jsonify([{
        'product_id': p.product_id,
        'name': p.name,
        'sku': p.sku,
        'unit_price': float(p.unit_price),
        'unit_of_measure': p.unit_of_measure,
    } for p in products])
