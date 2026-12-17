"""
Delivery Module - Manage deliveries with Google Maps tracking
"""
import uuid
import os
from datetime import datetime
from decimal import Decimal
from flask import (
    Blueprint, render_template, redirect, url_for, flash,
    request, jsonify
)
from flask_login import login_required, current_user

from project.models import (
    db, Order, Driver, Vehicle, Delivery, DeliveryUpdate, Notification, User, Role
)

delivery = Blueprint('delivery', __name__)

# Google Maps API Key
GOOGLE_MAPS_API_KEY = os.getenv('GOOGLE_MAPS_API_KEY', 'AIzaSyBRA5PobArE39mFtZJa5FuoXttX5rtIh_Q')

# Default RDC coordinates (Sri Lanka - can be customized)
DEFAULT_RDC_COORDS = {
    ' Colombo': (6.9271, 79.8612),
    ' Kandy': (7.2906, 80.6337),
    ' Galle': (6.0535, 80.2210),
    ' Jaffna': (9.6615, 80.0255),
    ' Anuradhapura': (8.3114, 80.4037),
}

DELIVERY_ROLES = {'Admin', 'Logistics', 'Manager', 'RDC_Staff'}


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


def _notify_delivery_completed(delivery):
    """Send notifications to Admin and Customer when delivery is completed"""
    # Get Admin users
    admin_users = User.query.join(Role).filter(Role.role_name == 'Admin').all()
    admin_user_ids = [u.id for u in admin_users]
    
    # Get customer user ID from the order
    customer_user_id = delivery.order.user_id
    
    # Combine unique user IDs (Admin + Customer)
    user_ids = list(set(admin_user_ids + [customer_user_id]))
    
    if user_ids:
        title = "Delivery Completed"
        message = f"Your order {delivery.order.order_ref} has been delivered successfully to {delivery.order.delivery_address}"
        _send_notification(user_ids, title, message, 'DELIVERY_COMPLETED', delivery.delivery_id)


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


def _generate_delivery_ref():
    return f"DEL-{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"


def _get_rdc_coordinates(rdc_name):
    """Get RDC coordinates from name or return default"""
    for key, coords in DEFAULT_RDC_COORDS.items():
        if key.lower() in rdc_name.lower():
            return coords
    return (6.9271, 79.8612)  # Default to Colombo


# ---------------------------------------------------------------------------
# 1. DELIVERY DASHBOARD
# ---------------------------------------------------------------------------

@delivery.route('/delivery')
@login_required
@role_required('Admin', 'Logistics', 'Manager', 'RDC_Staff')
def index():
    """Delivery dashboard with overview"""
    status_filter = request.args.get('status', '')
    
    query = Delivery.query
    if current_user.rdc_id and current_user.role.role_name in ('RDC_Staff', 'Manager'):
        query = query.join(Order).filter(Order.rdc_id == current_user.rdc_id)
    
    if status_filter:
        query = query.filter_by(status=status_filter)
    
    deliveries_list = query.order_by(Delivery.created_at.desc()).all()
    
    # Statistics
    stats = {
        'total': Delivery.query.count(),
        'pending': Delivery.query.filter_by(status='Pending').count(),
        'in_transit': Delivery.query.filter(Delivery.status.in_(['Assigned', 'In Transit', 'Out for Delivery'])).count(),
        'delivered': Delivery.query.filter_by(status='Delivered').count(),
    }
    
    return render_template(
        'delivery/index.html',
        deliveries=deliveries_list,
        stats=stats,
        selected_status=status_filter,
        api_key=GOOGLE_MAPS_API_KEY
    )


# ---------------------------------------------------------------------------
# 2. ASSIGN DELIVERY
# ---------------------------------------------------------------------------

@delivery.route('/delivery/assign/<int:order_id>', methods=['GET', 'POST'])
@login_required
@role_required('Admin', 'Logistics', 'Manager')
def assign_delivery(order_id):
    """Assign a delivery to a driver and vehicle"""
    order = Order.query.get_or_404(order_id)
    
    # Check if order can be delivered
    if order.status not in ['Pending', 'Confirmed', 'Processing']:
        flash(f'Order {order.order_ref} cannot be assigned for delivery. Current status: {order.status}', 'warning')
        return redirect(url_for('delivery.index'))
    
    # Check if delivery already exists
    existing = Delivery.query.filter_by(order_id=order_id).first()
    if existing:
        flash(f'Delivery already exists for order {order.order_ref}', 'info')
        return redirect(url_for('delivery.view_delivery', delivery_id=existing.delivery_id))
    
    drivers = Driver.query.all()
    vehicles = Vehicle.query.all()
    
    if request.method == 'POST':
        driver_id = request.form.get('driver_id', type=int)
        vehicle_id = request.form.get('vehicle_id', type=int)
        scheduled_date = request.form.get('scheduled_date')
        scheduled_time = request.form.get('scheduled_time')
        notes = request.form.get('notes', '').strip()
        
        # Get delivery coordinates - allow override from form
        form_lat = request.form.get('delivery_lat')
        form_lng = request.form.get('delivery_lng')
        
        # Get RDC coordinates as origin
        rdc_coords = _get_rdc_coordinates(order.rdc.name)
        
        # Use provided coordinates from form first (allows override)
        # Otherwise use coordinates from order
        # Finally fall back to default if neither available
        dest_lat = None
        dest_lng = None
        
        if form_lat and form_lng:
            try:
                dest_lat = float(form_lat)
                dest_lng = float(form_lng)
            except (ValueError, TypeError):
                dest_lat = None
                dest_lng = None
        
        if not dest_lat or not dest_lng:
            dest_lat = order.delivery_lat
            dest_lng = order.delivery_lng
        
        # If still no coordinates, show warning (don't default to Colombo)
        if not dest_lat or not dest_lng:
            flash('Warning: No delivery coordinates available. Please enter coordinates for GPS tracking.', 'warning')
        
        delivery_ref = _generate_delivery_ref()
        new_delivery = Delivery(
            delivery_ref=delivery_ref,
            order_id=order_id,
            driver_id=driver_id if driver_id else None,
            vehicle_id=vehicle_id if vehicle_id else None,
            status='Assigned',
            origin_lat=rdc_coords[0],
            origin_lng=rdc_coords[1],
            destination_lat=dest_lat,
            destination_lng=dest_lng,
            current_lat=rdc_coords[0],
            current_lng=rdc_coords[1],
            scheduled_date=datetime.strptime(scheduled_date, '%Y-%m-%d').date() if scheduled_date else None,
            scheduled_time=scheduled_time,
            delivery_notes=notes or None
        )
        
        db.session.add(new_delivery)
        
        # Update order status and coordinates if provided
        order.status = 'Shipped'
        
        # Save coordinates to order if provided (from form or computed)
        if dest_lat and dest_lng:
            order.delivery_lat = dest_lat
            order.delivery_lng = dest_lng
        
        db.session.commit()
        flash(f'Delivery {delivery_ref} assigned successfully!', 'success')
        return redirect(url_for('delivery.view_delivery', delivery_id=new_delivery.delivery_id))
    
    return render_template(
        'delivery/assign.html',
        order=order,
        drivers=drivers,
        vehicles=vehicles
    )


# ---------------------------------------------------------------------------
# 3. VIEW DELIVERY DETAILS WITH MAP
# ---------------------------------------------------------------------------

@delivery.route('/delivery/view/<int:delivery_id>')
@login_required
@role_required('Admin', 'Logistics', 'Manager', 'RDC_Staff', 'Customer')
def view_delivery(delivery_id):
    """View delivery details with Google Maps tracking"""
    delivery = Delivery.query.get_or_404(delivery_id)
    
    # Access control for customers
    if current_user.role.role_name == 'Customer':
        if delivery.order.user_id != current_user.id:
            from flask import abort
            abort(403)
    
    # Get location history for the map
    location_history = DeliveryUpdate.query.filter_by(
        delivery_id=delivery_id
    ).order_by(DeliveryUpdate.timestamp.asc()).all()
    
    return render_template(
        'delivery/view.html',
        delivery=delivery,
        location_history=location_history,
        api_key=GOOGLE_MAPS_API_KEY
    )


# ---------------------------------------------------------------------------
# 4. UPDATE DELIVERY STATUS
# ---------------------------------------------------------------------------

@delivery.route('/delivery/update-status/<int:delivery_id>', methods=['POST'])
@login_required
@role_required('Admin', 'Logistics', 'Manager')
def update_status(delivery_id):
    """Update delivery status"""
    delivery = Delivery.query.get_or_404(delivery_id)
    new_status = request.form.get('status')
    notes = request.form.get('notes', '').strip()
    
    valid_statuses = ['Pending', 'Assigned', 'In Transit', 'Out for Delivery', 
                      'Delivered', 'Failed', 'Returned']
    
    if new_status not in valid_statuses:
        flash('Invalid status', 'danger')
        return redirect(url_for('delivery.view_delivery', delivery_id=delivery_id))
    
    old_status = delivery.status
    delivery.status = new_status
    
    # Record status update
    update = DeliveryUpdate(
        delivery_id=delivery_id,
        status=new_status,
        latitude=delivery.current_lat,
        longitude=delivery.current_lng,
        notes=notes or f'Status changed from {old_status} to {new_status}'
    )
    db.session.add(update)
    
    # Update timestamps based on status
    if new_status == 'In Transit' and not delivery.picked_up_at:
        delivery.picked_up_at = datetime.utcnow()
    elif new_status == 'Delivered' and not delivery.delivered_at:
        delivery.delivered_at = datetime.utcnow()
        # Update order status
        delivery.order.status = 'Delivered'
        # Send notifications to Admin and Customer
        _notify_delivery_completed(delivery)
    elif new_status == 'Failed':
        delivery.failure_reason = notes or 'Delivery failed'
    
    db.session.commit()
    flash(f'Delivery status updated to {new_status}', 'success')
    return redirect(url_for('delivery.view_delivery', delivery_id=delivery_id))


# ---------------------------------------------------------------------------
# 5. UPDATE DRIVER LOCATION (for real-time tracking)
# ---------------------------------------------------------------------------

@delivery.route('/delivery/update-location/<int:delivery_id>', methods=['POST'])
@login_required
@role_required('Admin', 'Logistics', 'Manager', 'RDC_Staff')
def update_location(delivery_id):
    """Update current driver location"""
    delivery = Delivery.query.get_or_404(delivery_id)
    
    lat = request.form.get('latitude', type=float)
    lng = request.form.get('longitude', type=float)
    address = request.form.get('address', '').strip()
    notes = request.form.get('notes', '').strip()
    
    if lat and lng:
        delivery.current_lat = lat
        delivery.current_lng = lng
        delivery.last_location_update = datetime.utcnow()
        
        # Record the update
        update = DeliveryUpdate(
            delivery_id=delivery_id,
            latitude=lat,
            longitude=lng,
            address=address or None,
            status=delivery.status,
            notes=notes or 'Location update'
        )
        db.session.add(update)
        db.session.commit()
        
        flash('Location updated successfully', 'success')
    else:
        flash('Invalid coordinates', 'danger')
    
    return redirect(url_for('delivery.view_delivery', delivery_id=delivery_id))


# ---------------------------------------------------------------------------
# 6. AJAX: GET DELIVERY LOCATION (for real-time tracking)
# ---------------------------------------------------------------------------

@delivery.route('/delivery/api/location/<int:delivery_id>')
@login_required
def get_delivery_location(delivery_id):
    """API endpoint to get current delivery location (JSON)"""
    delivery = Delivery.query.get_or_404(delivery_id)
    
    # Access control
    if current_user.role.role_name == 'Customer':
        if delivery.order.user_id != current_user.id:
            return jsonify({'error': 'Unauthorized'}), 403
    
    return jsonify({
        'delivery_id': delivery.delivery_id,
        'delivery_ref': delivery.delivery_ref,
        'status': delivery.status,
        'current_lat': delivery.current_lat,
        'current_lng': delivery.current_lng,
        'destination_lat': delivery.destination_lat,
        'destination_lng': delivery.destination_lng,
        'origin_lat': delivery.origin_lat,
        'origin_lng': delivery.origin_lng,
        'last_update': delivery.last_location_update.isoformat() if delivery.last_location_update else None,
        'driver_name': delivery.driver.name if delivery.driver else None,
        'driver_phone': delivery.driver.phone if delivery.driver else None
    })


# ---------------------------------------------------------------------------
# 7. TRACK DELIVERY (Customer View)
# ---------------------------------------------------------------------------

@delivery.route('/delivery/track/<delivery_ref>')
@login_required
def track_delivery(delivery_ref):
    """Customer-facing delivery tracking page"""
    delivery = Delivery.query.filter_by(delivery_ref=delivery_ref).first_or_404()
    
    # Verify customer owns this order
    if delivery.order.user_id != current_user.id:
        from flask import abort
        abort(403)
    
    location_history = DeliveryUpdate.query.filter_by(
        delivery_id=delivery.delivery_id
    ).order_by(DeliveryUpdate.timestamp.asc()).all()
    
    return render_template(
        'delivery/track.html',
        delivery=delivery,
        location_history=location_history,
        api_key=GOOGLE_MAPS_API_KEY
    )


# ---------------------------------------------------------------------------
# 8. LIST ORDERS READY FOR DELIVERY
# ---------------------------------------------------------------------------

@delivery.route('/delivery/orders-ready')
@login_required
@role_required('Admin', 'Logistics', 'Manager', 'RDC_Staff')
def orders_ready():
    """List orders that are ready for delivery assignment"""
    query = Order.query.filter(
        Order.status.in_(['Pending', 'Confirmed', 'Processing'])
    )
    
    if current_user.rdc_id and current_user.role.role_name in ('RDC_Staff', 'Manager'):
        query = query.filter_by(rdc_id=current_user.rdc_id)
    
    # Exclude orders that already have deliveries
    order_ids_with_delivery = [d.order_id for d in Delivery.query.all()]
    query = query.filter(~Order.order_id.in_(order_ids_with_delivery))
    
    orders = query.order_by(Order.created_at.desc()).all()
    
    return render_template('delivery/orders_ready.html', orders=orders)


# ---------------------------------------------------------------------------
# 9. CANCEL DELIVERY
# ---------------------------------------------------------------------------

@delivery.route('/delivery/cancel/<int:delivery_id>', methods=['POST'])
@login_required
@role_required('Admin', 'Logistics', 'Manager')
def cancel_delivery(delivery_id):
    """Cancel a delivery"""
    delivery = Delivery.query.get_or_404(delivery_id)
    
    if delivery.status in ['Delivered', 'Returned']:
        flash(f'Cannot cancel a delivery that is already {delivery.status}', 'danger')
        return redirect(url_for('delivery.view_delivery', delivery_id=delivery_id))
    
    reason = request.form.get('reason', '').strip()
    delivery.status = 'Pending'
    delivery.delivery_notes = f'Cancelled: {reason}' if reason else 'Cancelled'
    
    # Revert order status
    delivery.order.status = 'Processing'
    
    db.session.commit()
    flash('Delivery cancelled successfully', 'success')
    return redirect(url_for('delivery.index'))
