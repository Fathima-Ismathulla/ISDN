from flask import Blueprint, render_template, jsonify, request, redirect, url_for
from flask_login import login_required, current_user
from project.models import db, Order, OrderItem, Delivery, Inventory, Product, StockTransfer, Invoice, Payment, User, Vehicle, Driver, Category
from sqlalchemy import func
from datetime import datetime, timedelta

dashboard = Blueprint('dashboard', __name__)

@dashboard.route('/dashboard')
@login_required
def index():
    """Main dashboard view with charts and filters"""
    # Redirect customers to order history instead of dashboard
    if current_user.role.role_name == 'Customer':
        return redirect(url_for('orders.order_history'))
    
    # Get user role for conditional rendering
    user_role = current_user.role.role_name
    
    # Define what each role can see
    role_config = {
        'Admin': {
            'show_all': True,
            'show_orders': True,
            'show_deliveries': True,
            'show_inventory': True,
            'show_financials': True,
            'show_reports': True
        },
        'Manager': {
            'show_all': True,
            'show_orders': True,
            'show_deliveries': True,
            'show_inventory': True,
            'show_financials': True,
            'show_reports': True
        },
        'RDC_Staff': {
            'show_all': False,
            'show_orders': True,
            'show_deliveries': False,
            'show_inventory': True,
            'show_financials': False,
            'show_reports': False
        },
        'Logistics': {
            'show_all': False,
            'show_orders': False,
            'show_deliveries': True,
            'show_inventory': False,
            'show_financials': False,
            'show_reports': False
        },
        'Customer': {
            'show_all': False,
            'show_orders': True,
            'show_deliveries': True,
            'show_inventory': False,
            'show_financials': False,
            'show_reports': False
        }
    }
    
    config = role_config.get(user_role, {'show_all': False, 'show_orders': False, 'show_deliveries': False, 'show_inventory': False, 'show_financials': False, 'show_reports': False})
    
    return render_template('dashboard/index.html', role_config=config, user_role=user_role)

@dashboard.route('/dashboard/data')
@login_required
def dashboard_data():
    """JSON API for dashboard data with optional filters"""
    # Get filter parameters
    date_range = request.args.get('date_range', '30')
    rdc_filter = request.args.get('rdc', 'all')
    status_filter = request.args.get('status', 'all')
    
    # Get user role
    user_role = current_user.role.role_name
    
    # Determine what data to show based on role
    show_orders = user_role in ['Admin', 'Manager', 'RDC_Staff', 'Customer']
    show_deliveries = user_role in ['Admin', 'Manager', 'Logistics', 'Customer']
    show_inventory = user_role in ['Admin', 'Manager', 'RDC_Staff']
    show_financials = user_role in ['Admin', 'Manager']
    
    try:
        date_range = int(date_range)
    except ValueError:
        date_range = 30
    
    # Calculate date filter
    start_date = datetime.utcnow() - timedelta(days=date_range)
    
    # Base queries
    order_query = Order.query.filter(Order.created_at >= start_date)
    delivery_query = Delivery.query.filter(Delivery.created_at >= start_date)
    invoice_query = Invoice.query.filter(Invoice.created_at >= start_date)
    
    # Apply RDC filter based on user role
    if user_role not in ['Admin', 'Manager'] and current_user.rdc_id:
        rdc_filter = str(current_user.rdc_id)
    elif rdc_filter == 'all' and user_role in ['Admin', 'Manager']:
        pass  # Admin/Manager can see all
        try:
            rdc_id = int(rdc_filter)
            order_query = order_query.filter(Order.rdc_id == rdc_id)
            delivery_query = delivery_query.join(Order).filter(Order.rdc_id == rdc_id)
            invoice_query = invoice_query.join(Order).filter(Order.rdc_id == rdc_id)
        except ValueError:
            pass
    
    # Get counts
    total_orders = order_query.count()
    pending_orders = order_query.filter(Order.status == 'Pending').count()
    completed_orders = order_query.filter(Order.status == 'Delivered').count()
    
    total_deliveries = delivery_query.count()
    pending_deliveries = delivery_query.filter(Delivery.status == 'Pending').count()
    in_transit_deliveries = delivery_query.filter(Delivery.status.in_(['In Transit', 'Out for Delivery'])).count()
    delivered = delivery_query.filter(Delivery.status == 'Delivered').count()
    
    # Revenue data
    total_revenue = db.session.query(func.sum(Order.total_amount)).filter(
        Order.created_at >= start_date
    ).scalar() or 0
    
    # Low stock items
    low_stock_count = Inventory.query.filter(
        Inventory.quantity <= Inventory.reorder_level
    ).count()
    
    # Total inventory value
    total_inventory_value = db.session.query(
        func.sum(Inventory.quantity * Product.unit_price)
    ).join(Product).scalar() or 0
    
    # Active deliveries
    active_deliveries = Delivery.query.filter(
        Delivery.status.in_(['Assigned', 'In Transit', 'Out for Delivery'])
    ).count()
    
    # Recent orders (last 7 days for chart)
    recent_orders = []
    for i in range(7):
        day = datetime.utcnow() - timedelta(days=6-i)
        day_start = day.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day.replace(hour=23, minute=59, second=59, microsecond=999999)
        
        count = Order.query.filter(
            Order.created_at >= day_start,
            Order.created_at <= day_end
        ).count()
        recent_orders.append({
            'date': day.strftime('%Y-%m-%d'),
            'label': day.strftime('%b %d'),
            'count': count
        })
    
    # Orders by status
    orders_by_status = []
    status_counts = db.session.query(
        Order.status,
        func.count(Order.order_id)
    ).group_by(Order.status).all()
    
    for status, count in status_counts:
        orders_by_status.append({'status': status, 'count': count})
    
    # Orders by day of week
    orders_by_day = []
    for i in range(7):
        day_start = datetime.utcnow() - timedelta(days=6-i)
        day_start = day_start.replace(hour=0, minute=0, second=0, microsecond=0)
        
        count = Order.query.filter(
            func.DATE(Order.created_at) == func.DATE(day_start)
        ).count()
        
        orders_by_day.append({
            'day': day_start.strftime('%A'),
            'count': count
        })
    
    # Top products
    top_products = db.session.query(
        Product.name,
        func.sum(OrderItem.quantity).label('total_sold')
    ).join(OrderItem).join(Order).filter(
        Order.created_at >= start_date
    ).group_by(Product.product_id, Product.name).order_by(
        func.sum(OrderItem.quantity).desc()
    ).limit(5).all()
    
    top_products_data = [{'name': p.name, 'quantity': int(p.total_sold)} for p in top_products]
    
    # Delivery performance
    delivery_performance = {
        'on_time': delivered,
        'late': delivery_query.filter(Delivery.status == 'Failed').count(),
        'pending': pending_deliveries
    }
    
    # Stock transfers in progress
    transfers_pending = StockTransfer.query.filter(
        StockTransfer.status.in_(['Pending', 'Approved', 'In Transit'])
    ).count()
    
    # Payment summary
    total_payments = db.session.query(func.sum(Payment.amount)).filter(
        Payment.created_at >= start_date
    ).scalar() or 0
    
    pending_payments = db.session.query(
        func.sum(Invoice.balance_due)
    ).filter(Invoice.status == 'Pending').scalar() or 0
    
    return jsonify({
        'summary': {
            'total_orders': total_orders,
            'pending_orders': pending_orders,
            'completed_orders': completed_orders,
            'total_deliveries': total_deliveries,
            'pending_deliveries': pending_deliveries,
            'in_transit_deliveries': in_transit_deliveries,
            'delivered': delivered,
            'total_revenue': float(total_revenue),
            'total_inventory_value': float(total_inventory_value),
            'low_stock_count': low_stock_count,
            'active_deliveries': active_deliveries,
            'transfers_pending': transfers_pending,
            'total_payments': float(total_payments),
            'pending_payments': float(pending_payments)
        },
        'charts': {
            'recent_orders': recent_orders,
            'orders_by_status': orders_by_status,
            'orders_by_day': orders_by_day,
            'top_products': top_products_data,
            'delivery_performance': delivery_performance
        }
    })

@dashboard.route('/dashboard/stats')
@login_required
def dashboard_stats():
    """Quick stats for dashboard cards"""
    # Today's stats
    today = datetime.utcnow().date()
    today_start = datetime.combine(today, datetime.min.time())
    today_end = datetime.combine(today, datetime.max.time())
    
    orders_today = Order.query.filter(
        Order.created_at >= today_start,
        Order.created_at <= today_end
    ).count()
    
    deliveries_today = Delivery.query.filter(
        Delivery.created_at >= today_start,
        Delivery.created_at <= today_end
    ).count()
    
    # This month
    month_start = today.replace(day=1)
    month_start_dt = datetime.combine(month_start, datetime.min.time())
    
    revenue_this_month = db.session.query(func.sum(Order.total_amount)).filter(
        Order.created_at >= month_start_dt,
        Order.status == 'Delivered'
    ).scalar() or 0
    
    # Pending counts
    pending_orders = Order.query.filter(Order.status == 'Pending').count()
    pending_deliveries = Delivery.query.filter(Delivery.status == 'Pending').count()
    low_stock = Inventory.query.filter(
        Inventory.quantity <= Inventory.reorder_level
    ).count()
    
    # Total counts
    total_customers = User.query.filter(User.role_id == 3).count()  # Assuming Customer role
    total_products = Product.query.filter(Product.is_active == True).count()
    total_vehicles = Vehicle.query.count()
    total_drivers = Driver.query.count()
    
    return jsonify({
        'orders_today': orders_today,
        'deliveries_today': deliveries_today,
        'revenue_this_month': float(revenue_this_month),
        'pending_orders': pending_orders,
        'pending_deliveries': pending_deliveries,
        'low_stock': low_stock,
        'total_customers': total_customers,
        'total_products': total_products,
        'total_vehicles': total_vehicles,
        'total_drivers': total_drivers
    })
