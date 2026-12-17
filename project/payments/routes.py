import uuid
from decimal import Decimal, InvalidOperation
from functools import wraps
from datetime import datetime

from flask import (
    Blueprint, render_template, redirect, url_for, flash,
    request, jsonify, abort, make_response
)
from flask_login import login_required, current_user

from project.models import (
    db, User, Customer, Invoice, Payment, PaymentAuditLog
)

payments = Blueprint('payments', __name__)

PAYMENT_ROLES = {'Admin', 'Manager', 'RDC_Staff'}
PAYMENT_METHODS = ['Credit Card', 'Debit Card', 'Bank Transfer', 'Mobile Payment', 'Cash']
PAYMENT_STATUSES = ['Completed', 'Pending', 'Failed', 'Refunded']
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


def _generate_payment_ref():
    return f"PAY-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"


def _generate_transaction_id():
    return f"TXN-{uuid.uuid4().hex[:12].upper()}"


def _log_audit(action, details, payment_id=None, invoice_id=None):
    log = PaymentAuditLog(
        payment_id=payment_id,
        invoice_id=invoice_id,
        action=action,
        details=details,
        performed_by=current_user.id,
    )
    db.session.add(log)


def _update_invoice_status(invoice):
    """Recalculate invoice status based on payments."""
    total_paid = db.session.query(
        db.func.coalesce(db.func.sum(Payment.amount), 0)
    ).filter(
        Payment.invoice_id == invoice.invoice_id,
        Payment.payment_status == 'Completed'
    ).scalar()

    invoice.amount_paid = Decimal(str(total_paid))
    invoice.balance_due = invoice.total_amount - invoice.amount_paid

    if invoice.balance_due <= 0:
        invoice.balance_due = Decimal('0.00')
        invoice.status = 'Paid'
    elif invoice.amount_paid > 0:
        invoice.status = 'Partial'
    elif invoice.due_date and invoice.due_date < datetime.utcnow().date():
        invoice.status = 'Overdue'
    else:
        invoice.status = 'Pending'


# ───────────────────────────── MAKE PAYMENT ─────────────────────────────

@payments.route('/payments')
@payments.route('/payments/<int:invoice_id>')
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff', 'Customer')
def make_payment_page(invoice_id=None):
    invoices_query = Invoice.query.filter(Invoice.status.in_(['Pending', 'Partial', 'Overdue']))

    if current_user.role.role_name == 'Customer':
        invoices_query = invoices_query.filter_by(customer_id=current_user.id)

    invoices = invoices_query.order_by(Invoice.created_at.desc()).all()
    customers = Customer.query.join(User).order_by(User.full_name).all()

    # If specific invoice_id provided, pre-select it
    selected_invoice = None
    if invoice_id:
        selected_invoice = Invoice.query.get(invoice_id)

    return render_template(
        'payments/make_payment.html',
        invoices=invoices,
        customers=customers,
        payment_methods=PAYMENT_METHODS,
        selected_invoice=selected_invoice,
    )


# ─────────────────────── CREATE INVOICE ───────────────────────────────

@payments.route('/payments/invoices/create', methods=['POST'])
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff')
def create_invoice():
    customer_id = request.form.get('customer_id', type=int)
    total_amount = request.form.get('total_amount', '').strip()
    due_date_str = request.form.get('due_date', '').strip()
    notes = request.form.get('notes', '').strip()

    if not customer_id:
        flash('Please select a customer.', 'danger')
        return redirect(url_for('payments.make_payment_page'))

    try:
        total_amount = Decimal(total_amount)
        if total_amount <= 0:
            raise ValueError
    except (InvalidOperation, ValueError):
        flash('Please enter a valid positive amount.', 'danger')
        return redirect(url_for('payments.make_payment_page'))

    due_date = None
    if due_date_str:
        try:
            due_date = datetime.strptime(due_date_str, '%Y-%m-%d').date()
        except ValueError:
            flash('Invalid due date format.', 'danger')
            return redirect(url_for('payments.make_payment_page'))

    invoice = Invoice(
        invoice_number=_generate_invoice_number(),
        customer_id=customer_id,
        total_amount=total_amount,
        balance_due=total_amount,
        due_date=due_date,
        notes=notes,
        created_by=current_user.id,
    )
    db.session.add(invoice)
    db.session.flush()

    _log_audit(
        'INVOICE_CREATED',
        f'Invoice {invoice.invoice_number} created for amount {total_amount}',
        invoice_id=invoice.invoice_id,
    )
    db.session.commit()

    flash(f'Invoice {invoice.invoice_number} created successfully.', 'success')
    return redirect(url_for('payments.make_payment_page'))


# ─────────────────────── PROCESS PAYMENT ──────────────────────────────

@payments.route('/payments/process', methods=['POST'])
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff', 'Customer')
def process_payment():
    invoice_id = request.form.get('invoice_id', type=int)
    amount_str = request.form.get('amount', '').strip()
    payment_method = request.form.get('payment_method', '').strip()
    card_last_four = request.form.get('card_last_four', '').strip()
    bank_name = request.form.get('bank_name', '').strip()
    mobile_number = request.form.get('mobile_number', '').strip()
    notes = request.form.get('notes', '').strip()

    if not invoice_id:
        flash('Please select an invoice.', 'danger')
        return redirect(url_for('payments.make_payment_page'))

    invoice = Invoice.query.get_or_404(invoice_id)

    if current_user.role.role_name == 'Customer':
        if invoice.customer_id != current_user.id:
            abort(403)

    if invoice.status in ('Paid', 'Cancelled'):
        flash(f'Invoice {invoice.invoice_number} is already {invoice.status.lower()}.', 'warning')
        return redirect(url_for('payments.make_payment_page'))

    try:
        amount = Decimal(amount_str)
        if amount <= 0:
            raise ValueError
    except (InvalidOperation, ValueError):
        flash('Please enter a valid positive payment amount.', 'danger')
        return redirect(url_for('payments.make_payment_page'))

    if amount > invoice.balance_due:
        flash(
            f'Payment amount (${amount:,.2f}) exceeds the balance due '
            f'(${invoice.balance_due:,.2f}). Overpayments are not allowed.',
            'danger'
        )
        return redirect(url_for('payments.make_payment_page'))

    if payment_method not in PAYMENT_METHODS:
        flash('Invalid payment method selected.', 'danger')
        return redirect(url_for('payments.make_payment_page'))

    if payment_method in ('Credit Card', 'Debit Card') and card_last_four:
        if not card_last_four.isdigit() or len(card_last_four) != 4:
            flash('Card last 4 digits must be exactly 4 numbers.', 'danger')
            return redirect(url_for('payments.make_payment_page'))

    payment = Payment(
        payment_ref=_generate_payment_ref(),
        invoice_id=invoice_id,
        amount=amount,
        payment_method=payment_method,
        payment_status='Completed',
        transaction_id=_generate_transaction_id(),
        card_last_four=card_last_four if card_last_four else None,
        bank_name=bank_name if bank_name else None,
        mobile_number=mobile_number if mobile_number else None,
        notes=notes,
        processed_by=current_user.id,
    )
    db.session.add(payment)
    db.session.flush()

    _update_invoice_status(invoice)

    _log_audit(
        'PAYMENT_PROCESSED',
        f'Payment {payment.payment_ref} of ${amount:,.2f} via {payment_method} '
        f'for Invoice {invoice.invoice_number}',
        payment_id=payment.payment_id,
        invoice_id=invoice.invoice_id,
    )
    db.session.commit()

    flash(
        f'Payment of ${amount:,.2f} processed successfully. '
        f'Reference: {payment.payment_ref}',
        'success'
    )
    return redirect(url_for('payments.make_payment_page'))


# ───────────────────────── PAYMENT HISTORY ────────────────────────────

@payments.route('/payments/history')
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff', 'Customer')
def payment_history():
    query = Payment.query.join(Invoice)

    if current_user.role.role_name == 'Customer':
        query = query.filter(Invoice.customer_id == current_user.id)

    status_filter = request.args.get('status', '').strip()
    method_filter = request.args.get('method', '').strip()
    search = request.args.get('search', '').strip()
    date_from = request.args.get('date_from', '').strip()
    date_to = request.args.get('date_to', '').strip()

    if status_filter:
        query = query.filter(Payment.payment_status == status_filter)
    if method_filter:
        query = query.filter(Payment.payment_method == method_filter)
    if search:
        query = query.filter(
            db.or_(
                Payment.payment_ref.ilike(f'%{search}%'),
                Invoice.invoice_number.ilike(f'%{search}%'),
                Payment.transaction_id.ilike(f'%{search}%'),
            )
        )
    if date_from:
        try:
            dt_from = datetime.strptime(date_from, '%Y-%m-%d')
            query = query.filter(Payment.created_at >= dt_from)
        except ValueError:
            pass
    if date_to:
        try:
            dt_to = datetime.strptime(date_to, '%Y-%m-%d').replace(hour=23, minute=59, second=59)
            query = query.filter(Payment.created_at <= dt_to)
        except ValueError:
            pass

    
    all_payments = Payment.query.order_by(Payment.payment_id.desc()).all()

    total_collected = sum(float(p.amount) for p in all_payments if p.payment_status == 'Completed')
    total_pending = sum(float(p.amount) for p in all_payments if p.payment_status == 'Pending')
    total_failed = sum(float(p.amount) for p in all_payments if p.payment_status == 'Failed')

    return render_template(
        'payments/payment_history.html',
        payments=all_payments,
        payment_methods=PAYMENT_METHODS,
        payment_statuses=PAYMENT_STATUSES,
        selected_status=status_filter,
        selected_method=method_filter,
        search_term=search,
        date_from=date_from,
        date_to=date_to,
        total_collected=total_collected,
        total_pending=total_pending,
        total_failed=total_failed,
    )

# ───────────────────────── VIEW RECEIPT ───────────────────────────────

@payments.route('/payments/receipt/<int:payment_id>')
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff', 'Customer')
def view_receipt(payment_id):
    payment = Payment.query.get_or_404(payment_id)

    if current_user.role.role_name == 'Customer' and payment.invoice.customer_id != current_user.id:
        abort(403)

    return render_template('payments/view_receipt.html', payment=payment)


# ─────────────────────── CANCEL INVOICE ───────────────────────────────

@payments.route('/payments/invoices/<int:invoice_id>/cancel', methods=['POST'])
@login_required
@role_required('Admin', 'Manager')
def cancel_invoice(invoice_id):
    invoice = Invoice.query.get_or_404(invoice_id)

    if invoice.status == 'Paid':
        flash('Cannot cancel a fully paid invoice.', 'warning')
        return redirect(url_for('payments.make_payment_page'))

    if invoice.amount_paid > 0:
        flash('Cannot cancel an invoice with existing payments. Refund payments first.', 'warning')
        return redirect(url_for('payments.make_payment_page'))

    invoice.status = 'Cancelled'
    _log_audit(
        'INVOICE_CANCELLED',
        f'Invoice {invoice.invoice_number} cancelled',
        invoice_id=invoice.invoice_id,
    )
    db.session.commit()

    flash(f'Invoice {invoice.invoice_number} has been cancelled.', 'info')
    return redirect(url_for('payments.make_payment_page'))


# ─────────────────────── REFUND PAYMENT ───────────────────────────────

@payments.route('/payments/<int:payment_id>/refund', methods=['POST'])
@login_required
@role_required('Admin', 'Manager')
def refund_payment(payment_id):
    payment = Payment.query.get_or_404(payment_id)

    if payment.payment_status != 'Completed':
        flash('Only completed payments can be refunded.', 'warning')
        return redirect(url_for('payments.payment_history'))

    payment.payment_status = 'Refunded'
    _update_invoice_status(payment.invoice)

    _log_audit(
        'PAYMENT_REFUNDED',
        f'Payment {payment.payment_ref} of ${payment.amount:,.2f} refunded',
        payment_id=payment.payment_id,
        invoice_id=payment.invoice_id,
    )
    db.session.commit()

    flash(f'Payment {payment.payment_ref} has been refunded.', 'info')
    return redirect(url_for('payments.payment_history'))


# ──────────────────────── JSON API ENDPOINTS ──────────────────────────

@payments.route('/api/payments/invoice-details')
@login_required
@role_required('Admin', 'Manager', 'RDC_Staff', 'Customer')
def api_invoice_details():
    invoice_id = request.args.get('invoice_id', type=int)
    if not invoice_id:
        return jsonify({'error': 'invoice_id is required'}), 400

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
    })


@payments.route('/api/payments/audit-log')
@login_required
@role_required('Admin', 'Manager')
def api_audit_log():
    limit = request.args.get('limit', 50, type=int)
    logs = (
        PaymentAuditLog.query
        .order_by(PaymentAuditLog.created_at.desc())
        .limit(limit)
        .all()
    )
    return jsonify([{
        'log_id': l.log_id,
        'action': l.action,
        'details': l.details,
        'performed_by': l.user.full_name,
        'created_at': l.created_at.isoformat(),
    } for l in logs])
