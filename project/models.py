from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime

db = SQLAlchemy()


class Role(db.Model):
    __tablename__ = 'roles'

    role_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    role_name = db.Column(db.String(50), nullable=False)

    users = db.relationship('User', backref='role', lazy=True)

    def __repr__(self):
        return f'<Role {self.role_name}>'


class User(UserMixin, db.Model):
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    emp_id = db.Column(db.String(50), nullable=False, unique=True)
    full_name = db.Column(db.String(255), nullable=False)
    dob = db.Column(db.Date, nullable=False)
    contact = db.Column(db.String(45), nullable=False)
    joined_date = db.Column(db.Date, nullable=False, default=datetime.utcnow().date)
    emp_status = db.Column(db.String(45), nullable=False)
    username = db.Column(db.String(100), nullable=False, unique=True)
    password = db.Column(db.String(255), nullable=False)
    role_id = db.Column(db.Integer, db.ForeignKey('roles.role_id'), nullable=False)
    gender = db.Column(db.String(20), nullable=True)
    email = db.Column(db.String(200), nullable=True)
    rdc_id = db.Column(db.Integer, db.ForeignKey('rdcs.rdc_id'), nullable=True)

    assigned_rdc = db.relationship('RDC', backref='staff_members', lazy=True)

    def set_password(self, password):
        self.password = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password, password)

    def __repr__(self):
        return f'<User {self.username}>'


class Customer(db.Model):
    __tablename__ = 'customers'

    customer_id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey('users.id'),  
        nullable=False
    )

    phone = db.Column(db.String(20))
    address = db.Column(db.String(255))

    user = db.relationship('User', backref='customer')

class Driver(db.Model):
    __tablename__ = 'drivers'

    driver_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    name = db.Column(db.String(100), nullable=True)
    phone = db.Column(db.String(20), nullable=True)

    def __repr__(self):
        return f'<Driver {self.name}>'


class Vehicle(db.Model):
    __tablename__ = 'vehicles'

    vehicle_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    plate_number = db.Column(db.String(50), nullable=True)
    capacity = db.Column(db.Integer, nullable=True)
    vehicle_name = db.Column(db.String(255), nullable=True)
    vehicle_type = db.Column(db.String(255), nullable=True)

    def __repr__(self):
        return f'<Vehicle {self.vehicle_name}>'


# ---------------------------------------------------------------------------
# Inventory Management Models
# ---------------------------------------------------------------------------

class RDC(db.Model):
    """Regional Distribution Center"""
    __tablename__ = 'rdcs'

    rdc_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    name = db.Column(db.String(150), nullable=False, unique=True)
    location = db.Column(db.String(255), nullable=False)
    contact_phone = db.Column(db.String(20), nullable=True)
    contact_email = db.Column(db.String(200), nullable=True)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    inventory_items = db.relationship('Inventory', backref='rdc', lazy=True)

    def __repr__(self):
        return f'<RDC {self.name}>'


class Category(db.Model):
    __tablename__ = 'categories'

    category_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    description = db.Column(db.String(255), nullable=True)

    products = db.relationship('Product', backref='category', lazy=True)

    def __repr__(self):
        return f'<Category {self.name}>'


class Product(db.Model):
    __tablename__ = 'products'

    product_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    sku = db.Column(db.String(50), nullable=False, unique=True)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    category_id = db.Column(db.Integer, db.ForeignKey('categories.category_id'), nullable=False)
    unit_price = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    unit_of_measure = db.Column(db.String(30), nullable=False, default='units')
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    inventory_items = db.relationship('Inventory', backref='product', lazy=True)

    def __repr__(self):
        return f'<Product {self.sku} - {self.name}>'


class Inventory(db.Model):
    """Stock level of a product at a specific RDC"""
    __tablename__ = 'inventory'

    inventory_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.product_id'), nullable=False)
    rdc_id = db.Column(db.Integer, db.ForeignKey('rdcs.rdc_id'), nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=0)
    reorder_level = db.Column(db.Integer, nullable=False, default=10)
    last_updated = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint('product_id', 'rdc_id', name='uq_product_rdc'),
    )

    @property
    def is_low_stock(self):
        return self.quantity <= self.reorder_level

    def __repr__(self):
        return f'<Inventory P:{self.product_id} RDC:{self.rdc_id} Qty:{self.quantity}>'


class StockMovement(db.Model):
    """Audit log for every stock change"""
    __tablename__ = 'stock_movements'

    movement_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    inventory_id = db.Column(db.Integer, db.ForeignKey('inventory.inventory_id'), nullable=False)
    movement_type = db.Column(db.String(30), nullable=False)  # IN, OUT, ADJUSTMENT, TRANSFER_IN, TRANSFER_OUT
    quantity_change = db.Column(db.Integer, nullable=False)
    quantity_before = db.Column(db.Integer, nullable=False)
    quantity_after = db.Column(db.Integer, nullable=False)
    reference_type = db.Column(db.String(50), nullable=True)  # transfer, manual, order, etc.
    reference_id = db.Column(db.Integer, nullable=True)
    reason = db.Column(db.String(500), nullable=True)
    performed_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    inventory = db.relationship('Inventory', backref='movements', lazy=True)
    user = db.relationship('User', backref='stock_movements', lazy=True)

    def __repr__(self):
        return f'<StockMovement {self.movement_type} {self.quantity_change:+d}>'


class StockTransfer(db.Model):
    """Inter-RDC stock transfer with status tracking"""
    __tablename__ = 'stock_transfers'

    transfer_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    transfer_ref = db.Column(db.String(30), nullable=False, unique=True)
    product_id = db.Column(db.Integer, db.ForeignKey('products.product_id'), nullable=False)
    source_rdc_id = db.Column(db.Integer, db.ForeignKey('rdcs.rdc_id'), nullable=False)
    destination_rdc_id = db.Column(db.Integer, db.ForeignKey('rdcs.rdc_id'), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(20), nullable=False, default='Pending')  # Pending, Approved, In Transit, Completed, Rejected, Cancelled
    notes = db.Column(db.Text, nullable=True)
    rejection_reason = db.Column(db.String(500), nullable=True)

    requested_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    approved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    completed_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    approved_at = db.Column(db.DateTime, nullable=True)
    shipped_at = db.Column(db.DateTime, nullable=True)
    completed_at = db.Column(db.DateTime, nullable=True)

    product = db.relationship('Product', backref='transfers', lazy=True)
    source_rdc = db.relationship('RDC', foreign_keys=[source_rdc_id], backref='outgoing_transfers')
    destination_rdc = db.relationship('RDC', foreign_keys=[destination_rdc_id], backref='incoming_transfers')
    requester = db.relationship('User', foreign_keys=[requested_by], backref='requested_transfers')
    approver = db.relationship('User', foreign_keys=[approved_by], backref='approved_transfers')
    completer = db.relationship('User', foreign_keys=[completed_by], backref='completed_transfers')

    def __repr__(self):
        return f'<StockTransfer {self.transfer_ref} {self.status}>'


class StockAlert(db.Model):
    """Low stock alert records"""
    __tablename__ = 'stock_alerts'

    alert_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    inventory_id = db.Column(db.Integer, db.ForeignKey('inventory.inventory_id'), nullable=False)
    alert_type = db.Column(db.String(30), nullable=False, default='LOW_STOCK')
    message = db.Column(db.String(500), nullable=False)
    is_resolved = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    resolved_at = db.Column(db.DateTime, nullable=True)

    inventory = db.relationship('Inventory', backref='alerts', lazy=True)

    def __repr__(self):
        return f'<StockAlert {self.alert_type} resolved={self.is_resolved}>'


class Notification(db.Model):
    """User notifications for stock alerts and delivery updates"""
    __tablename__ = 'notifications'

    notification_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    title = db.Column(db.String(100), nullable=False)
    message = db.Column(db.String(500), nullable=False)
    notification_type = db.Column(db.String(30), nullable=False)  # LOW_STOCK, DELIVERY_COMPLETED
    reference_id = db.Column(db.Integer, nullable=True)  # Can link to delivery_id, order_id, etc.
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    read_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship('User', backref='notifications', lazy=True)

    def __repr__(self):
        return f'<Notification {self.notification_id} {self.notification_type}>'

# ---------------------------------------------------------------------------
# Order Management Models
# ---------------------------------------------------------------------------

class Order(db.Model):
    """Customer order with status tracking"""
    __tablename__ = 'orders'

    order_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    order_ref = db.Column(db.String(30), nullable=False, unique=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    rdc_id = db.Column(db.Integer, db.ForeignKey('rdcs.rdc_id'), nullable=False)
    status = db.Column(db.String(30), nullable=False, default='Pending')  # Pending, Confirmed, Processing, Shipped, Delivered, Cancelled
    total_amount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    delivery_address = db.Column(db.String(500), nullable=True)
    delivery_lat = db.Column(db.Float, nullable=True)  # Latitude for delivery location
    delivery_lng = db.Column(db.Float, nullable=True)  # Longitude for delivery location
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = db.relationship('User', backref='orders', lazy=True)
    rdc = db.relationship('RDC', backref='orders', lazy=True)
    items = db.relationship('OrderItem', backref='order', lazy=True, cascade='all, delete-orphan')
    deliveries = db.relationship('Delivery', backref='order', lazy=True, cascade='all, delete-orphan')

    def _repr_(self):
        return f'<Order {self.order_ref} {self.status}>'


class OrderItem(db.Model):
    """Line item in an order"""
    __tablename__ = 'order_items'

    order_item_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    order_id = db.Column(db.Integer, db.ForeignKey('orders.order_id'), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('products.product_id'), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    unit_price = db.Column(db.Numeric(10, 2), nullable=False)
    line_total = db.Column(db.Numeric(12, 2), nullable=False)

    product = db.relationship('Product', backref='order_items', lazy=True)

    def _repr_(self):
        return f'<OrderItem Order:{self.order_id} Product:{self.product_id} Qty:{self.quantity}>'


# ---------------------------------------------------------------------------
# Delivery Management Models
# ---------------------------------------------------------------------------

class Delivery(db.Model):
    """Delivery tracking with driver and vehicle assignment"""
    __tablename__ = 'deliveries'

    delivery_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    delivery_ref = db.Column(db.String(30), nullable=False, unique=True)
    order_id = db.Column(db.Integer, db.ForeignKey('orders.order_id'), nullable=False)
    driver_id = db.Column(db.Integer, db.ForeignKey('drivers.driver_id'), nullable=True)
    vehicle_id = db.Column(db.Integer, db.ForeignKey('vehicles.vehicle_id'), nullable=True)
    
    # Status: Pending, Assigned, In Transit, Out for Delivery, Delivered, Failed, Returned
    status = db.Column(db.String(30), nullable=False, default='Pending')
    
    # Route information
    origin_lat = db.Column(db.Float, nullable=True)  # RDC/warehouse latitude
    origin_lng = db.Column(db.Float, nullable=True)  # RDC/warehouse longitude
    destination_lat = db.Column(db.Float, nullable=True)  # Customer delivery latitude
    destination_lng = db.Column(db.Float, nullable=True)  # Customer delivery longitude
    
    # Current driver location (updated periodically)
    current_lat = db.Column(db.Float, nullable=True)
    current_lng = db.Column(db.Float, nullable=True)
    last_location_update = db.Column(db.DateTime, nullable=True)
    
    # Timing
    scheduled_date = db.Column(db.Date, nullable=True)
    scheduled_time = db.Column(db.String(20), nullable=True)
    picked_up_at = db.Column(db.DateTime, nullable=True)
    delivered_at = db.Column(db.DateTime, nullable=True)
    
    # Additional info
    delivery_notes = db.Column(db.Text, nullable=True)
    failure_reason = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    driver = db.relationship('Driver', backref='deliveries', lazy=True)
    vehicle = db.relationship('Vehicle', backref='deliveries', lazy=True)
    location_updates = db.relationship('DeliveryUpdate', backref='delivery', lazy=True, cascade='all, delete-orphan')
    
    def __repr__(self):
        return f'<Delivery {self.delivery_ref} {self.status}>'


class DeliveryUpdate(db.Model):
    """Location and status updates for deliveries"""
    __tablename__ = 'delivery_updates'

    update_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    delivery_id = db.Column(db.Integer, db.ForeignKey('deliveries.delivery_id'), nullable=False)
    
    # Location data
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    address = db.Column(db.String(500), nullable=True)
    
    # Status at this update
    status = db.Column(db.String(30), nullable=True)
    
    # Additional info
    notes = db.Column(db.String(500), nullable=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    
    def __repr__(self):
        return f'<DeliveryUpdate {self.delivery_id} {self.status}>'


# ---------------------------------------------------------------------------
# Payment Management Models
# ---------------------------------------------------------------------------

class Invoice(db.Model):
    __tablename__ = 'invoices'

    invoice_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    invoice_number = db.Column(db.String(30), nullable=False, unique=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    total_amount = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    amount_paid = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    balance_due = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    status = db.Column(db.String(20), nullable=False, default='Pending')
    due_date = db.Column(db.Date, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    customer = db.relationship('User', foreign_keys=[customer_id], backref='invoices_received')
    creator = db.relationship('User', foreign_keys=[created_by], backref='invoices_created')
    items = db.relationship('InvoiceItem', backref='invoice', lazy=True, cascade='all, delete-orphan')
    payments = db.relationship('Payment', backref='invoice', lazy=True, order_by='Payment.created_at.desc()')

    def __repr__(self):
        return f'<Invoice {self.invoice_number} {self.status}>'


class InvoiceItem(db.Model):
    __tablename__ = 'invoice_items'

    item_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.invoice_id'), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey('products.product_id'), nullable=True)
    description = db.Column(db.String(255), nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    unit_price = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    subtotal = db.Column(db.Numeric(12, 2), nullable=False, default=0)

    product = db.relationship('Product', backref='invoice_items', lazy=True)

    def __repr__(self):
        return f'<InvoiceItem {self.description} x{self.quantity}>'


class Payment(db.Model):
    __tablename__ = 'payments'

    payment_id = db.Column(db.Integer, primary_key=True)
    payment_ref = db.Column(db.String(50), unique=True, nullable=False)
    amount = db.Column(db.Float, nullable=False)
    payment_status = db.Column(db.String(20))   
    payment_method = db.Column(db.String(50), nullable=False)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.invoice_id'))
    processed_by = db.Column(db.Integer, db.ForeignKey('users.id'))  
    transaction_id = db.Column(db.String(100))
    card_last_four = db.Column(db.String(4))
    bank_name = db.Column(db.String(50))
    mobile_number = db.Column(db.String(15))
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=db.func.now())

    processor = db.relationship('User', foreign_keys=[processed_by], backref='payments_processed')

    def __repr__(self):
        return f'<Payment {self.payment_id} {self.status}>'


class PaymentAuditLog(db.Model):
    __tablename__ = 'payment_audit_logs'

    log_id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    payment_id = db.Column(db.Integer, db.ForeignKey('payments.payment_id'), nullable=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.invoice_id'), nullable=True)
    action = db.Column(db.String(50), nullable=False)
    details = db.Column(db.Text, nullable=True)
    performed_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship('User', foreign_keys=[performed_by], backref='payment_audit_logs')

    def __repr__(self):
        return f'<PaymentAuditLog {self.action}>'
