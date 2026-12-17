from flask import Blueprint, render_template, request, redirect, url_for, flash, make_response
from flask_login import login_required, current_user
from sqlalchemy import func, extract
from sqlalchemy.orm import joinedload
from datetime import datetime, timedelta
from project.models import db, Order, OrderItem, Product, Inventory, Delivery, StockTransfer, StockMovement, Payment, Invoice, User, Category, RDC
from io import BytesIO
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image
from reportlab.lib.enums import TA_CENTER, TA_LEFT
import xlsxwriter

reports = Blueprint('reports', __name__)

# Access control - only Manager and Admin can access reports
@reports.before_request
def check_access():
    if not current_user.is_authenticated:
        return redirect(url_for('auth.login'))
    if current_user.role.role_name not in ['Manager', 'Admin']:
        flash('You do not have permission to access reports.', 'danger')
        return redirect(url_for('dashboard.index'))


@reports.route('/')
def index():
    """Reports dashboard - overview of available reports"""
    return render_template('reports/index.html')


@reports.route('/sales')
def sales_report():
    """Sales Report - orders and revenue analysis"""
    # Get date filter parameters
    period = request.args.get('period', 'month')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    rdc_id = request.args.get('rdc_id')
    
    # Build date range based on period
    if start_date and end_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d')
            end = datetime.strptime(end_date, '%Y-%m-%d')
        except ValueError:
            start = datetime.now().replace(day=1)
            end = datetime.now()
    else:
        end = datetime.now()
        if period == 'week':
            start = end - timedelta(days=7)
        elif period == 'month':
            start = end.replace(day=1)
        elif period == 'quarter':
            month = (end.month - 1) // 3 * 3 + 1
            start = end.replace(month=month, day=1)
        elif period == 'year':
            start = end.replace(month=1, day=1)
        else:
            start = end.replace(day=1)
    
    # Base query for orders
    query = Order.query.filter(
        Order.created_at >= start,
        Order.created_at <= end
    )
    
    # Filter by RDC if specified
    if rdc_id:
        query = query.filter(Order.rdc_id == rdc_id)
    
    orders = query.order_by(Order.created_at.desc()).all()
    
    # Calculate totals
    total_orders = len(orders)
    total_revenue = sum(float(o.total_amount) for o in orders if o.status != 'Cancelled')
    cancelled_orders = len([o for o in orders if o.status == 'Cancelled'])
    
    # Orders by status
    orders_by_status = {}
    for order in orders:
        status = order.status
        if status not in orders_by_status:
            orders_by_status[status] = {'count': 0, 'total': 0}
        orders_by_status[status]['count'] += 1
        orders_by_status[status]['total'] += float(order.total_amount)
    
    # Daily/Weekly/Monthly sales data for chart
    sales_by_period = {}
    for order in orders:
        if order.status != 'Cancelled':
            if period == 'week':
                key = order.created_at.strftime('%Y-%m-%d')
            elif period == 'month':
                key = order.created_at.strftime('%Y-%m-%d')
            elif period == 'quarter':
                key = order.created_at.strftime('%Y-W%W')
            else:
                key = order.created_at.strftime('%Y-%m')
            
            if key not in sales_by_period:
                sales_by_period[key] = {'orders': 0, 'revenue': 0}
            sales_by_period[key]['orders'] += 1
            sales_by_period[key]['revenue'] += float(order.total_amount)
    
    # Top selling products
    product_sales = {}
    for order in orders:
        if order.status != 'Cancelled':
            for item in order.items:
                product_name = item.product.name if item.product else 'Unknown'
                if product_name not in product_sales:
                    product_sales[product_name] = {'quantity': 0, 'revenue': 0}
                product_sales[product_name]['quantity'] += item.quantity
                product_sales[product_name]['revenue'] += float(item.line_total)
    
    top_products = sorted(product_sales.items(), key=lambda x: x[1]['revenue'], reverse=True)[:10]
    
    # Get RDCs for filter
    rdcs = RDC.query.filter_by(is_active=True).all()
    
    return render_template('reports/sales.html',
                          orders=orders,
                          total_orders=total_orders,
                          total_revenue=total_revenue,
                          cancelled_orders=cancelled_orders,
                          orders_by_status=orders_by_status,
                          sales_by_period=sales_by_period,
                          top_products=top_products,
                          rdcs=rdcs,
                          period=period,
                          start_date=start.strftime('%Y-%m-%d'),
                          end_date=end.strftime('%Y-%m-%d'),
                          selected_rdc=rdc_id)


@reports.route('/reports/inventory')
def inventory_report():
    """Inventory Report - stock levels and movements"""
    # Get filter parameters
    rdc_id = request.args.get('rdc_id')
    category_id = request.args.get('category_id')
    low_stock_only = request.args.get('low_stock') == '1'
    
    # Base query for inventory
    query = Inventory.query.join(Product)
    
    # Filter by RDC
    if rdc_id:
        query = query.filter(Inventory.rdc_id == rdc_id)
    
    # Filter by category
    if category_id:
        query = query.filter(Product.category_id == category_id)
    
    # Filter low stock items
    if low_stock_only:
        query = query.filter(Inventory.quantity <= Inventory.reorder_level)
    
    inventory_items = query.order_by(Inventory.quantity.asc()).all()
    
    # Calculate statistics
    total_items = len(inventory_items)
    low_stock_count = len([i for i in inventory_items if i.quantity <= i.reorder_level])
    out_of_stock_count = len([i for i in inventory_items if i.quantity == 0])
    total_value = sum(float(i.quantity * i.product.unit_price) for i in inventory_items)
    
    # Category breakdown
    category_stats = {}
    for item in inventory_items:
        cat_name = item.product.category.name if item.product.category else 'Uncategorized'
        if cat_name not in category_stats:
            category_stats[cat_name] = {'count': 0, 'quantity': 0, 'value': 0}
        category_stats[cat_name]['count'] += 1
        category_stats[cat_name]['quantity'] += item.quantity
        category_stats[cat_name]['value'] += float(item.quantity * item.product.unit_price)
    
    # Recent stock movements (last 30 days)
    thirty_days_ago = datetime.now() - timedelta(days=30)
    recent_movements = db.session.query(
        StockMovement,
        Product.name,
        Inventory.rdc_id,
        RDC.name
    ).join(
        Inventory, StockMovement.inventory_id == Inventory.inventory_id
    ).join(
        Product, Inventory.product_id == Product.product_id
    ).join(
        RDC, Inventory.rdc_id == RDC.rdc_id
    ).filter(
        StockMovement.created_at >= thirty_days_ago
    ).order_by(StockMovement.created_at.desc()).limit(50).all()
    
    # Stock transfer status
    transfer_stats = db.session.query(
        StockTransfer.status,
        func.count(StockTransfer.transfer_id)
    ).group_by(StockTransfer.status).all()
    
    # Get RDCs and Categories for filters
    rdcs = RDC.query.filter_by(is_active=True).all()
    categories = Category.query.all()
    
    return render_template('reports/inventory.html',
                          inventory_items=inventory_items,
                          total_items=total_items,
                          low_stock_count=low_stock_count,
                          out_of_stock_count=out_of_stock_count,
                          total_value=total_value,
                          category_stats=category_stats,
                          recent_movements=recent_movements,
                          transfer_stats=transfer_stats,
                          rdcs=rdcs,
                          categories=categories,
                          selected_rdc=rdc_id,
                          selected_category=category_id,
                          low_stock_only=low_stock_only)


@reports.route('/reports/delivery')
def delivery_report():
    """Delivery Performance Report"""
    # Get date filter parameters
    period = request.args.get('period', 'month')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    # Build date range based on period
    if start_date and end_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d')
            end = datetime.strptime(end_date, '%Y-%m-%d')
        except ValueError:
            start = datetime.now().replace(day=1)
            end = datetime.now()
    else:
        end = datetime.now()
        if period == 'week':
            start = end - timedelta(days=7)
        elif period == 'month':
            start = end.replace(day=1)
        elif period == 'quarter':
            month = (end.month - 1) // 3 * 3 + 1
            start = end.replace(month=month, day=1)
        elif period == 'year':
            start = end.replace(month=1, day=1)
        else:
            start = end.replace(day=1)
    
    # Query deliveries
    deliveries = Delivery.query.filter(
        Delivery.created_at >= start,
        Delivery.created_at <= end
    ).order_by(Delivery.created_at.desc()).all()
    
    # Calculate statistics
    total_deliveries = len(deliveries)
    delivered = len([d for d in deliveries if d.status == 'Delivered'])
    failed = len([d for d in deliveries if d.status == 'Failed'])
    in_transit = len([d for d in deliveries if d.status in ['Assigned', 'In Transit', 'Out for Delivery']])
    pending = len([d for d in deliveries if d.status == 'Pending'])
    
    # Calculate on-time delivery rate
    on_time = 0
    late = 0
    for d in deliveries:
        if d.status == 'Delivered' and d.scheduled_date:
            if d.delivered_at and d.delivered_at.date() <= d.scheduled_date:
                on_time += 1
            else:
                late += 1
    
    on_time_rate = (on_time / (on_time + late) * 100) if (on_time + late) > 0 else 0
    
    # Deliveries by status
    deliveries_by_status = {}
    for d in deliveries:
        status = d.status
        if status not in deliveries_by_status:
            deliveries_by_status[status] = 0
        deliveries_by_status[status] += 1
    
    # Driver performance
    driver_stats = {}
    for d in deliveries:
        if d.driver:
            driver_name = d.driver.name
            if driver_name not in driver_stats:
                driver_stats[driver_name] = {'total': 0, 'delivered': 0, 'failed': 0}
            driver_stats[driver_name]['total'] += 1
            if d.status == 'Delivered':
                driver_stats[driver_name]['delivered'] += 1
            elif d.status == 'Failed':
                driver_stats[driver_name]['failed'] += 1
    
    # Sort drivers by delivery count
    top_drivers = sorted(driver_stats.items(), key=lambda x: x[1]['total'], reverse=True)[:10]
    
    # Daily delivery trends
    delivery_trends = {}
    for d in deliveries:
        key = d.created_at.strftime('%Y-%m-%d')
        if key not in delivery_trends:
            delivery_trends[key] = {'total': 0, 'delivered': 0, 'failed': 0}
        delivery_trends[key]['total'] += 1
        if d.status == 'Delivered':
            delivery_trends[key]['delivered'] += 1
        elif d.status == 'Failed':
            delivery_trends[key]['failed'] += 1
    
    return render_template('reports/delivery.html',
                          deliveries=deliveries,
                          total_deliveries=total_deliveries,
                          delivered=delivered,
                          failed=failed,
                          in_transit=in_transit,
                          pending=pending,
                          on_time_rate=on_time_rate,
                          deliveries_by_status=deliveries_by_status,
                          top_drivers=top_drivers,
                          delivery_trends=delivery_trends,
                          period=period,
                          start_date=start.strftime('%Y-%m-%d'),
                          end_date=end.strftime('%Y-%m-%d'))


@reports.route('/export/<report_type>')
def export_report(report_type):
    """Export report data (placeholder for PDF/Excel export)"""
    flash(f'Export functionality for {report_type} report is not yet implemented.', 'info')
    if report_type == 'sales':
        return redirect(url_for('reports.sales_report'))
    elif report_type == 'inventory':
        return redirect(url_for('reports.inventory_report'))
    elif report_type == 'delivery':
        return redirect(url_for('reports.delivery_report'))
    else:
        return redirect(url_for('reports.index'))


@reports.route('/export/sales/pdf')
def export_sales_pdf():
    """Export Sales Report as PDF"""
    period = request.args.get('period', 'month')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    rdc_id = request.args.get('rdc_id')
    
    if start_date and end_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d')
            end = datetime.strptime(end_date, '%Y-%m-%d')
        except ValueError:
            start = datetime.now().replace(day=1)
            end = datetime.now()
    else:
        end = datetime.now()
        if period == 'week':
            start = end - timedelta(days=7)
        elif period == 'month':
            start = end.replace(day=1)
        elif period == 'quarter':
            month = (end.month - 1) // 3 * 3 + 1
            start = end.replace(month=month, day=1)
        elif period == 'year':
            start = end.replace(month=1, day=1)
        else:
            start = end.replace(day=1)
    
    # Use eager loading for relationships
    query = Order.query.options(
        joinedload(Order.items).joinedload(OrderItem.product),
        joinedload(Order.rdc)
    ).filter(Order.created_at >= start, Order.created_at <= end)
    if rdc_id:
        query = query.filter(Order.rdc_id == rdc_id)
    orders = query.order_by(Order.created_at.desc()).all()
    
    total_orders = len(orders)
    total_revenue = sum(float(o.total_amount) for o in orders if o.status != 'Cancelled')
    cancelled = len([o for o in orders if o.status == 'Cancelled'])
    avg_value = total_revenue / total_orders if total_orders > 0 else 0
    
    # Orders by status
    orders_by_status = {}
    for order in orders:
        status = order.status
        if status not in orders_by_status:
            orders_by_status[status] = {'count': 0, 'total': 0}
        orders_by_status[status]['count'] += 1
        orders_by_status[status]['total'] += float(order.total_amount)
    
    # Top selling products
    product_sales = {}
    for order in orders:
        if order.status != 'Cancelled':
            for item in order.items:
                product_name = item.product.name if item.product else 'Unknown'
                if product_name not in product_sales:
                    product_sales[product_name] = {'quantity': 0, 'revenue': 0}
                product_sales[product_name]['quantity'] += item.quantity
                product_sales[product_name]['revenue'] += float(item.line_total)
    
    top_products = sorted(product_sales.items(), key=lambda x: x[1]['revenue'], reverse=True)[:10]
    
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=0.5*inch, bottomMargin=0.5*inch)
    elements = []
    styles = getSampleStyleSheet()
    
    title_style = ParagraphStyle('CustomTitle', parent=styles['Heading1'], fontSize=18, spaceAfter=20, alignment=TA_CENTER)
    heading_style = ParagraphStyle('CustomHeading', parent=styles['Heading2'], fontSize=12, spaceBefore=15, spaceAfter=10)
    
    elements.append(Paragraph("ISDN - Sales Report", title_style))
    elements.append(Paragraph(f"Period: {start.strftime('%Y-%m-%d')} to {end.strftime('%Y-%m-%d')}", styles['Normal']))
    elements.append(Paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}", styles['Normal']))
    elements.append(Spacer(1, 20))
    
    # Summary Table
    elements.append(Paragraph("Sales Summary", heading_style))
    summary_data = [['Total Orders', 'Total Revenue', 'Cancelled Orders', 'Avg Order Value'],
                    [str(total_orders), f"Rs {total_revenue:,.2f}", str(cancelled), f"Rs {avg_value:,.2f}"]]
    summary_table = Table(summary_data, colWidths=[1.5*inch, 1.5*inch, 1.5*inch, 1.5*inch])
    summary_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#008080')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#f0f0f0')),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(summary_table)
    elements.append(Spacer(1, 15))
    
    # Orders by Status Table
    elements.append(Paragraph("Orders by Status", heading_style))
    status_data = [['Status', 'Count', 'Total Amount']]
    for status, data in orders_by_status.items():
        status_data.append([status, str(data['count']), f"Rs {data['total']:,.2f}"])
    
    # Always add table, even if empty
    status_table = Table(status_data, colWidths=[2*inch, 1.5*inch, 2*inch])
    status_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#008080')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.white),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(status_table)
    elements.append(Spacer(1, 15))
    
    # Top Selling Products Table
    elements.append(Paragraph("Top Selling Products", heading_style))
    product_data = [['Rank', 'Product', 'Qty Sold', 'Revenue']]
    for idx, (product, data) in enumerate(top_products, 1):
        product_data.append([str(idx), product[:30] + '...' if len(product) > 30 else product, str(data['quantity']), f"Rs {data['revenue']:,.2f}"])
    
    # Always add table, even if empty
    product_table = Table(product_data, colWidths=[0.6*inch, 2.5*inch, 1*inch, 1.5*inch])
    product_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#008080')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.white),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(product_table)
    elements.append(Spacer(1, 15))
    
    # Order Details Table
    elements.append(Paragraph("Order Details", heading_style))
    order_data = [['Order ID', 'Date', 'Customer', 'RDC', 'Status', 'Total']]
    for order in orders:
        rdc_name = order.rdc.name if order.rdc else 'N/A'
        customer_name = order.user.full_name if order.user else 'N/A'
        order_data.append([
            str(order.order_id),
            order.created_at.strftime('%Y-%m-%d'),
            customer_name[:20] + '...' if len(customer_name) > 20 else customer_name,
            rdc_name[:15] + '...' if len(rdc_name) > 15 else rdc_name,
            order.status,
            f"Rs {float(order.total_amount):,.2f}"
        ])
    
    # Always add table, even if empty
    order_table = Table(order_data, colWidths=[0.8*inch, 0.9*inch, 1.5*inch, 1.2*inch, 1*inch, 1.2*inch])
    order_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#008080')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 10),
        ('BACKGROUND', (0, 1), (-1, -1), colors.white),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(order_table)
    
    doc.build(elements)
    buffer.seek(0)
    
    response = make_response(buffer.getvalue())
    response.headers['Content-Type'] = 'application/pdf'
    response.headers['Content-Disposition'] = f'attachment; filename=sales_report_{datetime.now().strftime("%Y%m%d")}.pdf'
    return response


@reports.route('/export/inventory/pdf')
def export_inventory_pdf():
    """Export Inventory Report as PDF"""
    rdc_id = request.args.get('rdc_id')
    category_id = request.args.get('category_id')
    low_stock_only = request.args.get('low_stock') == '1'
    
    # Use eager loading for relationships
    query = Inventory.query.options(
        joinedload(Inventory.product).joinedload(Product.category),
        joinedload(Inventory.rdc)
    ).join(Product)
    if rdc_id:
        query = query.filter(Inventory.rdc_id == rdc_id)
    if category_id:
        query = query.filter(Product.category_id == category_id)
    if low_stock_only:
        query = query.filter(Inventory.quantity <= Inventory.reorder_level)
    
    inventory_items = query.order_by(Inventory.quantity.asc()).all()
    
    total_items = len(inventory_items)
    low_stock_count = len([i for i in inventory_items if i.quantity <= i.reorder_level])
    out_of_stock = len([i for i in inventory_items if i.quantity == 0])
    total_value = sum(float(i.quantity * i.product.unit_price) for i in inventory_items)
    
    # Category breakdown
    category_stats = {}
    for item in inventory_items:
        cat_name = item.product.category.name if item.product and item.product.category else 'Uncategorized'
        if cat_name not in category_stats:
            category_stats[cat_name] = {'quantity': 0, 'value': 0}
        category_stats[cat_name]['quantity'] += item.quantity
        category_stats[cat_name]['value'] += float(item.quantity * item.product.unit_price)
    
    # Transfer status
    transfer_stats = db.session.query(
        StockTransfer.status,
        func.count(StockTransfer.transfer_id)
    ).group_by(StockTransfer.status).all()
    
    # Recent stock movements (last 30 days)
    thirty_days_ago = datetime.now() - timedelta(days=30)
    recent_movements = db.session.query(
        StockMovement,
        Product.name,
        Inventory.rdc_id,
        RDC.name
    ).join(
        Inventory, StockMovement.inventory_id == Inventory.inventory_id
    ).join(
        Product, Inventory.product_id == Product.product_id
    ).join(
        RDC, Inventory.rdc_id == RDC.rdc_id
    ).filter(
        StockMovement.created_at >= thirty_days_ago
    ).order_by(StockMovement.created_at.desc()).limit(50).all()
    
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=0.5*inch, bottomMargin=0.5*inch)
    elements = []
    styles = getSampleStyleSheet()
    
    title_style = ParagraphStyle('CustomTitle', parent=styles['Heading1'], fontSize=18, spaceAfter=20, alignment=TA_CENTER)
    heading_style = ParagraphStyle('CustomHeading', parent=styles['Heading2'], fontSize=12, spaceBefore=15, spaceAfter=10)
    
    elements.append(Paragraph("ISDN - Inventory Report", title_style))
    elements.append(Paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}", styles['Normal']))
    elements.append(Spacer(1, 20))
    
    # Summary Table
    elements.append(Paragraph("Inventory Summary", heading_style))
    summary_data = [['Total Items', 'Low Stock', 'Out of Stock', 'Total Value'],
                    [str(total_items), str(low_stock_count), str(out_of_stock), f"${total_value:,.2f}"]]
    summary_table = Table(summary_data, colWidths=[1.5*inch, 1.5*inch, 1.5*inch, 1.5*inch])
    summary_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#008080')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#f0f0f0')),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(summary_table)
    elements.append(Spacer(1, 15))
    
    # Category Table
    elements.append(Paragraph("Inventory by Category", heading_style))
    cat_data = [['Category', 'Total Quantity', 'Total Value']]
    for cat, data in category_stats.items():
        cat_data.append([cat, str(data['quantity']), f"${data['value']:,.2f}"])
    
    # Always add table, even if empty
    cat_table = Table(cat_data, colWidths=[2.5*inch, 1.5*inch, 1.5*inch])
    cat_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#008080')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.white),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(cat_table)
    elements.append(Spacer(1, 15))
    
    # Transfer Status Table
    elements.append(Paragraph("Stock Transfer Status", heading_style))
    trans_data = [['Status', 'Count']]
    for status, count in transfer_stats:
        trans_data.append([status, str(count)])
    
    # Always add table, even if empty
    trans_table = Table(trans_data, colWidths=[2.5*inch, 2*inch])
    trans_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#008080')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.white),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(trans_table)
    elements.append(Spacer(1, 15))
    
    # Recent Stock Movements Table
    elements.append(Paragraph("Recent Stock Movements (Last 30 Days)", heading_style))
    movement_data = [['Date', 'Product', 'RDC', 'Type', 'Qty Change', 'Reference']]
    for movement, product_name, rdc_id, rdc_name in recent_movements:
        ref = f"{movement.reference_type or ''} #{movement.reference_id or ''}" if movement.reference_type else '-'
        movement_data.append([
            movement.created_at.strftime('%Y-%m-%d'),
            product_name[:25] + '...' if len(product_name) > 25 else product_name,
            rdc_name[:20] + '...' if len(rdc_name) > 20 else rdc_name,
            movement.movement_type,
            str(movement.quantity_change),
            ref[:20] if ref and len(ref) > 20 else ref
        ])
    
    # Always add table, even if empty
    movement_table = Table(movement_data, colWidths=[0.9*inch, 1.5*inch, 1.2*inch, 0.7*inch, 0.8*inch, 1.2*inch])
    movement_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#008080')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 10),
        ('BACKGROUND', (0, 1), (-1, -1), colors.white),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(movement_table)
    elements.append(Spacer(1, 15))
    
    # Inventory Items Table
    elements.append(Paragraph("Inventory Items", heading_style))
    item_data = [['Product', 'SKU', 'RDC', 'Qty', 'Reorder', 'Unit Price', 'Total Value', 'Status']]
    for item in inventory_items[:50]:  # Limit to 50 items for PDF
        status = 'Out of Stock' if item.quantity == 0 else ('Low Stock' if item.quantity <= item.reorder_level else 'In Stock')
        item_data.append([
            item.product.name[:20] + '...' if len(item.product.name) > 20 else item.product.name,
            item.product.sku[:10] if item.product.sku else '-',
            item.rdc.name[:15] + '...' if len(item.rdc.name) > 15 else item.rdc.name,
            str(item.quantity),
            str(item.reorder_level),
            f"${float(item.product.unit_price):,.2f}",
            f"${float(item.quantity * item.product.unit_price):,.2f}",
            status
        ])
    
    # Always add table, even if empty
    item_table = Table(item_data, colWidths=[1.3*inch, 0.7*inch, 1*inch, 0.4*inch, 0.6*inch, 0.8*inch, 0.9*inch, 0.8*inch])
    item_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#008080')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 7),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 8),
        ('BACKGROUND', (0, 1), (-1, -1), colors.white),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(item_table)
    
    doc.build(elements)
    buffer.seek(0)
    
    response = make_response(buffer.getvalue())
    response.headers['Content-Type'] = 'application/pdf'
    response.headers['Content-Disposition'] = f'attachment; filename=inventory_report_{datetime.now().strftime("%Y%m%d")}.pdf'
    return response


@reports.route('/export/delivery/pdf')
def export_delivery_pdf():
    """Export Delivery Report as PDF"""
    period = request.args.get('period', 'month')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    if start_date and end_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d')
            end = datetime.strptime(end_date, '%Y-%m-%d')
        except ValueError:
            start = datetime.now().replace(day=1)
            end = datetime.now()
    else:
        end = datetime.now()
        if period == 'week':
            start = end - timedelta(days=7)
        elif period == 'month':
            start = end.replace(day=1)
        elif period == 'quarter':
            month = (end.month - 1) // 3 * 3 + 1
            start = end.replace(month=month, day=1)
        elif period == 'year':
            start = end.replace(month=1, day=1)
        else:
            start = end.replace(day=1)
    
    # Use eager loading for relationships
    deliveries = Delivery.query.options(
        joinedload(Delivery.order),
        joinedload(Delivery.driver)
    ).filter(
        Delivery.created_at >= start,
        Delivery.created_at <= end
    ).order_by(Delivery.created_at.desc()).all()
    
    total = len(deliveries)
    delivered = len([d for d in deliveries if d.status == 'Delivered'])
    failed = len([d for d in deliveries if d.status == 'Failed'])
    in_transit = len([d for d in deliveries if d.status in ['Assigned', 'In Transit', 'Out for Delivery']])
    pending = len([d for d in deliveries if d.status == 'Pending'])
    
    # On-time rate
    on_time = 0
    late = 0
    for d in deliveries:
        if d.status == 'Delivered' and d.scheduled_date:
            if d.delivered_at and d.delivered_at.date() <= d.scheduled_date:
                on_time += 1
            else:
                late += 1
    on_time_rate = (on_time / (on_time + late) * 100) if (on_time + late) > 0 else 0
    
    # Deliveries by status
    deliveries_by_status = {}
    for d in deliveries:
        status = d.status
        if status not in deliveries_by_status:
            deliveries_by_status[status] = 0
        deliveries_by_status[status] += 1
    
    # Driver performance
    driver_stats = {}
    for d in deliveries:
        if d.driver:
            driver_name = d.driver.name
            if driver_name not in driver_stats:
                driver_stats[driver_name] = {'total': 0, 'delivered': 0, 'failed': 0}
            driver_stats[driver_name]['total'] += 1
            if d.status == 'Delivered':
                driver_stats[driver_name]['delivered'] += 1
            elif d.status == 'Failed':
                driver_stats[driver_name]['failed'] += 1
    
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=0.5*inch, bottomMargin=0.5*inch)
    elements = []
    styles = getSampleStyleSheet()
    
    title_style = ParagraphStyle('CustomTitle', parent=styles['Heading1'], fontSize=18, spaceAfter=20, alignment=TA_CENTER)
    heading_style = ParagraphStyle('CustomHeading', parent=styles['Heading2'], fontSize=12, spaceBefore=15, spaceAfter=10)
    
    elements.append(Paragraph("ISDN - Delivery Performance Report", title_style))
    elements.append(Paragraph(f"Period: {start.strftime('%Y-%m-%d')} to {end.strftime('%Y-%m-%d')}", styles['Normal']))
    elements.append(Paragraph(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}", styles['Normal']))
    elements.append(Spacer(1, 20))
    
    # Summary Table
    elements.append(Paragraph("Delivery Summary", heading_style))
    summary_data = [['Total', 'Delivered', 'In Transit', 'Pending', 'Failed', 'On-Time Rate'],
                    [str(total), str(delivered), str(in_transit), str(pending), str(failed), f"{on_time_rate:.1f}%"]]
    summary_table = Table(summary_data, colWidths=[1*inch] * 6)
    summary_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#008080')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#f0f0f0')),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(summary_table)
    elements.append(Spacer(1, 15))
    
    # Deliveries by Status Table
    elements.append(Paragraph("Deliveries by Status", heading_style))
    status_data = [['Status', 'Count', 'Percentage']]
    for status, count in deliveries_by_status.items():
        status_data.append([status, str(count), f"{count/total*100:.1f}%"])
    
    # Always add table, even if empty
    status_table = Table(status_data, colWidths=[2*inch, 1.5*inch, 1.5*inch])
    status_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#008080')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.white),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(status_table)
    elements.append(Spacer(1, 15))
    
    # Driver Performance Table
    elements.append(Paragraph("Driver Performance", heading_style))
    driver_data = [['Driver', 'Total', 'Successful', 'Failed', 'Success Rate']]
    for driver, stats in driver_stats.items():
        rate = f"{stats['delivered']/stats['total']*100:.1f}%" if stats['total'] > 0 else 'N/A'
        driver_data.append([driver, str(stats['total']), str(stats['delivered']), str(stats['failed']), rate])
    
    # Always add table, even if empty
    driver_table = Table(driver_data, colWidths=[1.8*inch, 1*inch, 1*inch, 1*inch, 1.2*inch])
    driver_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#008080')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.white),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(driver_table)
    elements.append(Spacer(1, 15))
    
    # Delivery Details Table
    elements.append(Paragraph("Delivery Details", heading_style))
    delivery_data = [['Order ID', 'Customer', 'Driver', 'Status', 'Scheduled', 'Delivered']]
    for d in deliveries[:50]:  # Limit to 50 for PDF
        customer_name = d.order.customer_name if d.order else 'N/A'
        driver_name = d.driver.name if d.driver else 'Unassigned'
        scheduled = d.scheduled_date.strftime('%Y-%m-%d') if d.scheduled_date else '-'
        delivered = d.delivered_at.strftime('%Y-%m-%d') if d.delivered_at else '-'
        delivery_data.append([
            str(d.order_id),
            customer_name[:20] + '...' if len(customer_name) > 20 else customer_name,
            driver_name[:20] + '...' if len(driver_name) > 20 else driver_name,
            d.status,
            scheduled,
            delivered
        ])
    
    # Always add table, even if empty
    delivery_table = Table(delivery_data, colWidths=[0.8*inch, 1.5*inch, 1.3*inch, 1*inch, 1*inch, 1.2*inch])
    delivery_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#008080')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 10),
        ('BACKGROUND', (0, 1), (-1, -1), colors.white),
        ('GRID', (0, 0), (-1, -1), 1, colors.black)
    ]))
    elements.append(delivery_table)
    
    doc.build(elements)
    buffer.seek(0)
    
    response = make_response(buffer.getvalue())
    response.headers['Content-Type'] = 'application/pdf'
    response.headers['Content-Disposition'] = f'attachment; filename=delivery_report_{datetime.now().strftime("%Y%m%d")}.pdf'
    return response


# ==================== EXCEL EXPORTS ====================

@reports.route('/export/sales/excel')
def export_sales_excel():
    """Export Sales Report as Excel"""
    period = request.args.get('period', 'month')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    rdc_id = request.args.get('rdc_id')
    
    if start_date and end_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d')
            end = datetime.strptime(end_date, '%Y-%m-%d')
        except ValueError:
            start = datetime.now().replace(day=1)
            end = datetime.now()
    else:
        end = datetime.now()
        if period == 'week':
            start = end - timedelta(days=7)
        elif period == 'month':
            start = end.replace(day=1)
        elif period == 'quarter':
            month = (end.month - 1) // 3 * 3 + 1
            start = end.replace(month=month, day=1)
        elif period == 'year':
            start = end.replace(month=1, day=1)
        else:
            start = end.replace(day=1)
    
    # Use eager loading for relationships
    query = Order.query.options(
        joinedload(Order.items).joinedload(OrderItem.product),
        joinedload(Order.rdc)
    ).filter(Order.created_at >= start, Order.created_at <= end)
    if rdc_id:
        query = query.filter(Order.rdc_id == rdc_id)
    orders = query.order_by(Order.created_at.desc()).all()
    
    total_orders = len(orders)
    total_revenue = sum(float(o.total_amount) for o in orders if o.status != 'Cancelled')
    cancelled = len([o for o in orders if o.status == 'Cancelled'])
    avg_value = total_revenue / total_orders if total_orders > 0 else 0
    
    # Orders by status
    orders_by_status = {}
    for order in orders:
        status = order.status
        if status not in orders_by_status:
            orders_by_status[status] = {'count': 0, 'total': 0}
        orders_by_status[status]['count'] += 1
        orders_by_status[status]['total'] += float(order.total_amount)
    
    # Top selling products
    product_sales = {}
    for order in orders:
        if order.status != 'Cancelled':
            for item in order.items:
                product_name = item.product.name if item.product else 'Unknown'
                if product_name not in product_sales:
                    product_sales[product_name] = {'quantity': 0, 'revenue': 0}
                product_sales[product_name]['quantity'] += item.quantity
                product_sales[product_name]['revenue'] += float(item.line_total)
    
    top_products = sorted(product_sales.items(), key=lambda x: x[1]['revenue'], reverse=True)[:10]
    
    buffer = BytesIO()
    workbook = xlsxwriter.Workbook(buffer, {'in_memory': True})
    
    # Summary sheet
    summary = workbook.add_worksheet('Summary')
    summary.write('A1', 'ISDN - Sales Report')
    summary.write('A2', f'Period: {start.strftime("%Y-%m-%d")} to {end.strftime("%Y-%m-%d")}')
    summary.write('A3', f'Generated: {datetime.now().strftime("%Y-%m-%d %H:%M")}')
    summary.write('A5', 'Summary')
    summary.write('A6', 'Total Orders')
    summary.write('B6', total_orders)
    summary.write('A7', 'Total Revenue')
    summary.write('B7', total_revenue)
    summary.write('A8', 'Cancelled Orders')
    summary.write('B8', cancelled)
    summary.write('A9', 'Avg Order Value')
    summary.write('B9', avg_value)
    
    # Orders by Status sheet
    status_sheet = workbook.add_worksheet('Orders by Status')
    status_sheet.write('A1', 'Status')
    status_sheet.write('B1', 'Count')
    status_sheet.write('C1', 'Total Amount')
    row = 1
    for status, data in orders_by_status.items():
        status_sheet.write(f'A{row+1}', status)
        status_sheet.write(f'B{row+1}', data['count'])
        status_sheet.write(f'C{row+1}', data['total'])
        row += 1
    
    # Top Selling Products sheet
    products_sheet = workbook.add_worksheet('Top Products')
    products_sheet.write('A1', 'Rank')
    products_sheet.write('B1', 'Product')
    products_sheet.write('C1', 'Quantity Sold')
    products_sheet.write('D1', 'Revenue')
    row = 1
    for idx, (product, data) in enumerate(top_products, 1):
        products_sheet.write(f'A{row+1}', idx)
        products_sheet.write(f'B{row+1}', product)
        products_sheet.write(f'C{row+1}', data['quantity'])
        products_sheet.write(f'D{row+1}', data['revenue'])
        row += 1
    
    # Orders sheet
    orders_sheet = workbook.add_worksheet('Orders')
    orders_sheet.write('A1', 'Order ID')
    orders_sheet.write('B1', 'Date')
    orders_sheet.write('C1', 'Customer')
    orders_sheet.write('D1', 'RDC')
    orders_sheet.write('E1', 'Status')
    orders_sheet.write('F1', 'Total')
    
    for i, order in enumerate(orders, start=2):
        orders_sheet.write(f'A{i}', order.order_id)
        orders_sheet.write(f'B{i}', order.created_at.strftime('%Y-%m-%d'))
        orders_sheet.write(f'C{i}', order.customer_name if hasattr(order, 'customer_name') else (order.user.full_name if order.user else 'N/A'))
        orders_sheet.write(f'D{i}', order.rdc.name if order.rdc else 'N/A')
        orders_sheet.write(f'E{i}', order.status)
        orders_sheet.write(f'F{i}', float(order.total_amount))
    
    workbook.close()
    buffer.seek(0)
    
    response = make_response(buffer.getvalue())
    response.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    response.headers['Content-Disposition'] = f'attachment; filename=sales_report_{datetime.now().strftime("%Y%m%d")}.xlsx'
    return response


@reports.route('/export/inventory/excel')
def export_inventory_excel():
    """Export Inventory Report as Excel"""
    rdc_id = request.args.get('rdc_id')
    category_id = request.args.get('category_id')
    low_stock_only = request.args.get('low_stock') == '1'
    
    # Use eager loading for relationships
    query = Inventory.query.options(
        joinedload(Inventory.product).joinedload(Product.category),
        joinedload(Inventory.rdc)
    ).join(Product)
    if rdc_id:
        query = query.filter(Inventory.rdc_id == rdc_id)
    if category_id:
        query = query.filter(Product.category_id == category_id)
    if low_stock_only:
        query = query.filter(Inventory.quantity <= Inventory.reorder_level)
    
    inventory_items = query.order_by(Inventory.quantity.asc()).all()
    
    buffer = BytesIO()
    workbook = xlsxwriter.Workbook(buffer, {'in_memory': True})
    
    # Summary sheet
    summary = workbook.add_worksheet('Summary')
    summary.write('A1', 'ISDN - Inventory Report')
    summary.write('A2', f'Generated: {datetime.now().strftime("%Y-%m-%d %H:%M")}')
    summary.write('A4', 'Summary')
    summary.write('A5', 'Total Items')
    summary.write('B5', len(inventory_items))
    summary.write('A6', 'Low Stock Items')
    summary.write('B6', len([i for i in inventory_items if i.quantity <= i.reorder_level]))
    summary.write('A7', 'Out of Stock')
    summary.write('B7', len([i for i in inventory_items if i.quantity == 0]))
    
    # Inventory sheet
    inv_sheet = workbook.add_worksheet('Inventory')
    inv_sheet.write('A1', 'SKU')
    inv_sheet.write('B1', 'Product')
    inv_sheet.write('C1', 'Category')
    inv_sheet.write('D1', 'RDC')
    inv_sheet.write('E1', 'Quantity')
    inv_sheet.write('F1', 'Reorder Level')
    inv_sheet.write('G1', 'Unit Price')
    inv_sheet.write('H1', 'Status')
    
    for i, item in enumerate(inventory_items, start=2):
        status = 'Out of Stock' if item.quantity == 0 else ('Low Stock' if item.quantity <= item.reorder_level else 'OK')
        inv_sheet.write(f'A{i}', item.product.sku if item.product else 'N/A')
        inv_sheet.write(f'B{i}', item.product.name if item.product else 'N/A')
        inv_sheet.write(f'C{i}', item.product.category.name if item.product and item.product.category else 'N/A')
        inv_sheet.write(f'D{i}', item.rdc.name if item.rdc else 'N/A')
        inv_sheet.write(f'E{i}', item.quantity)
        inv_sheet.write(f'F{i}', item.reorder_level)
        inv_sheet.write(f'G{i}', float(item.product.unit_price) if item.product else 0)
        inv_sheet.write(f'H{i}', status)
    
    workbook.close()
    buffer.seek(0)
    
    response = make_response(buffer.getvalue())
    response.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    response.headers['Content-Disposition'] = f'attachment; filename=inventory_report_{datetime.now().strftime("%Y%m%d")}.xlsx'
    return response


@reports.route('/export/delivery/excel')
def export_delivery_excel():
    """Export Delivery Report as Excel"""
    period = request.args.get('period', 'month')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    if start_date and end_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d')
            end = datetime.strptime(end_date, '%Y-%m-%d')
        except ValueError:
            start = datetime.now().replace(day=1)
            end = datetime.now()
    else:
        end = datetime.now()
        if period == 'week':
            start = end - timedelta(days=7)
        elif period == 'month':
            start = end.replace(day=1)
        elif period == 'quarter':
            month = (end.month - 1) // 3 * 3 + 1
            start = end.replace(month=month, day=1)
        elif period == 'year':
            start = end.replace(month=1, day=1)
        else:
            start = end.replace(day=1)
    
    # Use eager loading for relationships
    deliveries = Delivery.query.options(
        joinedload(Delivery.order),
        joinedload(Delivery.driver)
    ).filter(
        Delivery.created_at >= start,
        Delivery.created_at <= end
    ).order_by(Delivery.created_at.desc()).all()
    
    total = len(deliveries)
    delivered = len([d for d in deliveries if d.status == 'Delivered'])
    failed = len([d for d in deliveries if d.status == 'Failed'])
    in_transit = len([d for d in deliveries if d.status in ['Assigned', 'In Transit', 'Out for Delivery']])
    pending = len([d for d in deliveries if d.status == 'Pending'])
    
    # Deliveries by status
    deliveries_by_status = {}
    for d in deliveries:
        status = d.status
        if status not in deliveries_by_status:
            deliveries_by_status[status] = 0
        deliveries_by_status[status] += 1
    
    # Driver performance
    driver_stats = {}
    for d in deliveries:
        if d.driver:
            driver_name = d.driver.name
            if driver_name not in driver_stats:
                driver_stats[driver_name] = {'total': 0, 'delivered': 0, 'failed': 0}
            driver_stats[driver_name]['total'] += 1
            if d.status == 'Delivered':
                driver_stats[driver_name]['delivered'] += 1
            elif d.status == 'Failed':
                driver_stats[driver_name]['failed'] += 1
    
    buffer = BytesIO()
    workbook = xlsxwriter.Workbook(buffer, {'in_memory': True})
    
    # Summary sheet
    summary = workbook.add_worksheet('Summary')
    summary.write('A1', 'ISDN - Delivery Report')
    summary.write('A2', f'Period: {start.strftime("%Y-%m-%d")} to {end.strftime("%Y-%m-%d")}')
    summary.write('A3', f'Generated: {datetime.now().strftime("%Y-%m-%d %H:%M")}')
    summary.write('A5', 'Summary')
    summary.write('A6', 'Total Deliveries')
    summary.write('B6', total)
    summary.write('A7', 'Delivered')
    summary.write('B7', delivered)
    summary.write('A8', 'In Transit')
    summary.write('B8', in_transit)
    summary.write('A9', 'Pending')
    summary.write('B9', pending)
    summary.write('A10', 'Failed')
    summary.write('B10', failed)
    
    # Deliveries by Status sheet
    status_sheet = workbook.add_worksheet('By Status')
    status_sheet.write('A1', 'Status')
    status_sheet.write('B1', 'Count')
    status_sheet.write('C1', 'Percentage')
    row = 1
    for status, count in deliveries_by_status.items():
        status_sheet.write(f'A{row+1}', status)
        status_sheet.write(f'B{row+1}', count)
        status_sheet.write(f'C{row+1}', count/total*100 if total > 0 else 0)
        row += 1
    
    # Driver Performance sheet
    driver_sheet = workbook.add_worksheet('Driver Performance')
    driver_sheet.write('A1', 'Driver')
    driver_sheet.write('B1', 'Total')
    driver_sheet.write('C1', 'Delivered')
    driver_sheet.write('D1', 'Failed')
    driver_sheet.write('E1', 'Success Rate')
    row = 1
    for driver, stats in driver_stats.items():
        rate = stats['delivered']/stats['total']*100 if stats['total'] > 0 else 0
        driver_sheet.write(f'A{row+1}', driver)
        driver_sheet.write(f'B{row+1}', stats['total'])
        driver_sheet.write(f'C{row+1}', stats['delivered'])
        driver_sheet.write(f'D{row+1}', stats['failed'])
        driver_sheet.write(f'E{row+1}', rate)
        row += 1
    
    # Deliveries sheet
    del_sheet = workbook.add_worksheet('Deliveries')
    del_sheet.write('A1', 'Delivery Ref')
    del_sheet.write('B1', 'Order ID')
    del_sheet.write('C1', 'Customer')
    del_sheet.write('D1', 'Driver')
    del_sheet.write('E1', 'Status')
    del_sheet.write('F1', 'Scheduled')
    del_sheet.write('G1', 'Delivered At')
    
    for i, delivery in enumerate(deliveries, start=2):
        customer_name = delivery.order.customer_name if delivery.order else 'N/A'
        del_sheet.write(f'A{i}', delivery.delivery_ref)
        del_sheet.write(f'B{i}', delivery.order_id)
        del_sheet.write(f'C{i}', customer_name)
        del_sheet.write(f'D{i}', delivery.driver.name if delivery.driver else 'Unassigned')
        del_sheet.write(f'E{i}', delivery.status)
        del_sheet.write(f'F{i}', delivery.scheduled_date.strftime('%Y-%m-%d') if delivery.scheduled_date else 'Not Scheduled')
        del_sheet.write(f'G{i}', delivery.delivered_at.strftime('%Y-%m-%d') if delivery.delivered_at else '-')
    
    workbook.close()
    buffer.seek(0)
    
    response = make_response(buffer.getvalue())
    response.headers['Content-Type'] = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    response.headers['Content-Disposition'] = f'attachment; filename=delivery_report_{datetime.now().strftime("%Y%m%d")}.xlsx'
    return response
