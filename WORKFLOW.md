# ISDN System Complete Workflow

## Overview

The ISDN (IslandLink Sales Distribution Network) is a comprehensive Flask-based distribution management system that handles inventory, orders, deliveries, payments, and user management.

---

## 1. User Creation & Authentication

### 1.1 Self-Registration (Signup)
- **Route:** `/auth/signup`
- **Process:**
  1. Navigate to signup page
  2. Fill form: Full Name, DOB, Contact, Username, Role, Password
  3. System creates User record with auto-generated Employee ID (EMP####)
  4. Password hashed using Werkzeug
  5. If role is Customer, creates Customer record
  6. Redirect to login

### 1.2 Admin-Created User
- **Route:** `/admin/users/add` (requires Admin role)
- **Process:**
  1. Admin fills: Employee ID, Full Name, DOB, Contact, Username, Email, Role, Status, Password
  2. Validates unique username and employee ID
  3. Password hashed and stored

### 1.3 Login Workflow
- **Route:** `/auth/login`
- **Process:**
  1. Enter username and password
  2. Query User by username
  3. Verify password hash
  4. Call `login_user(user)` from Flask-Login
  5. Redirect to `/dashboard`

### 1.4 Logout
- **Route:** `/auth/logout`
- **Process:** `logout_user()` clears session, redirects to login

---

## 2. Role-Based Access Control

### Available Roles:
| Role | Access Level |
|------|--------------|
| Admin | Full system access |
| Manager | All major features |
| RDC_Staff | Orders, Inventory |
| Logistics | Deliveries only |
| Customer | Own orders, deliveries |

### Dashboard Configuration (per role):
- Admin/Manager: All features visible
- RDC_Staff: Orders, Inventory
- Logistics: Deliveries only
- Customer: Own orders, deliveries

---

## 3. ORDERS MODULE

**File:** [`project/orders/routes.py`](project/orders/routes.py)

### How It Works:

#### 3.1 Browse Products
- **Route:** `/orders/products`
- **Access:** Admin, Customer, RDC_Staff, Manager
- **Process:**
  1. View all active products with categories
  2. Search by name or SKU
  3. Filter by category
  4. See total stock across all RDCs
  5. See best RDC with most stock

#### 3.2 Add to Cart
- **Route:** `/orders/products/add-to-cart` (POST)
- **Process:**
  1. Select product and quantity
  2. Select RDC (or auto-select best RDC)
  3. Check available stock
  4. Add to session-based cart
  5. Cart format: `{product_id_rdc_id: {quantity, rdc_id}}`

#### 3.3 View Cart
- **Route:** `/orders/cart`
- **Features:**
  - List all cart items
  - Update quantities
  - Remove items
  - Clear cart
  - Shows line totals and grand total

#### 3.4 Checkout / Process Order
- **Route:** `/orders/checkout` (GET/POST)
- **Process:**
  1. Review cart items
  2. Enter delivery address
  3. Add notes
  4. Submit order
  5. System:
     - Generates order reference (ORD-YYYYMMDD-XXXXXX)
     - Creates Order record
     - **Automatically creates Invoice with line items from order**
     - Deducts stock from Inventory
     - Creates StockMovement audit records
     - Checks for low stock and creates alerts
     - Clears cart
  6. Order status: "Pending"
  7. Invoice status: "Pending" (ready for payment)

#### 3.5 Order History
- **Route:** `/orders/history`
- **Access Control:**
  - Customers see only their orders
  - RDC_Staff see orders from their RDC
  - Admin/Manager see all orders
- **Features:**
  - Filter by status
  - Search by order reference or address

#### 3.6 Order Detail
- **Route:** `/orders/history/<order_id>`
- Shows complete order with items and delivery status

---

## 4. AUTOMATIC INVOICE GENERATION

When a customer places an order through checkout, the system automatically:
1. Creates an Invoice record linked to the customer (user)
2. Generates unique invoice number (INV-YYYYMMDD-XXXXXX)
3. Creates InvoiceItem records from all order items (product, quantity, price)
4. Sets invoice status to "Pending"
5. Sets balance_due equal to total_amount

The customer can then:
- View the invoice at `/invoices/<invoice_id>`
- Make payment at `/payments` using the invoice
- Track payment status

This automation eliminates the need for manual invoice creation and ensures every order has an associated invoice ready for payment.

---

## 5. INVENTORY MODULE

**File:** [`project/inventory/routes.py`](project/inventory/routes.py)

### How It Works:

#### 4.1 View Inventory
- **Route:** `/inventory`
- **Access, RDC_Staff
- **Features:**
  - View stock levels across:** Admin, Manager RDCs
  - Filter by RDC, category
  - Search products
  - Show low-stock items
  - Display stock alerts
  - Show total inventory value

#### 4.2 Add Stock (Manual Adjustment)
- **Route:** `/inventory/add-stock` (GET/POST)
- **Access:** Admin, RDC_Staff
- **Movement Types:**
  - IN: Add stock
  - OUT: Remove stock
  - ADJUSTMENT: Correct stock count
- **Process:**
  1. Select product and RDC
  2. Enter quantity
  3. Select movement type
  4. Add reason (optional)
  5. System records StockMovement audit
  6. Check for low stock and create alerts
  7. Send notifications to Admin/RDC Staff

#### 4.3 Stock Transfers (Inter-RDC)
- **Route:** `/inventory/transfers`
- **Process:**
  1. Create transfer request:
     - Select product
     - Select source RDC
     - Select destination RDC
     - Enter quantity
     - Add notes
  2. Status flow: Pending → Approved → In Transit → Completed
  3. Approval: Manager/Admin approves pending transfers
  4. Ship: RDC_Staff ships (deducts from source)
  5. Complete: RDC_Staff receives (adds to destination)

#### 4.4 Stock Alerts & Notifications
- Automatic alerts when stock falls below reorder level
- Notifications sent to Admin and relevant RDC Staff

---

## 5. DELIVERY MODULE

**File:** [`project/delivery/routes.py`](project/delivery/routes.py)

### How It Works:

#### 5.1 Delivery Dashboard
- **Route:** `/delivery`
- **Access:** Admin, Logistics, Manager, RDC_Staff
- **Shows:**
  - All deliveries with status
  - Statistics (total, pending, in-transit, delivered)
  - Filter by status

#### 5.2 Assign Delivery
- **Route:** `/delivery/assign/<order_id>`
- **Access:** Admin, Logistics, Manager
- **Process:**
  1. Select order (must be Pending/Confirmed/Processing)
  2. Select driver
  3. Select vehicle
  4. Set scheduled date and time
  5. Add delivery notes
  6. System:
     - Generates delivery reference (DEL-YYYYMMDD-XXXXXX)
     - Gets RDC coordinates as origin
     - Sets destination from order
     - Updates order status to "Shipped"

#### 5.3 View Delivery Details
- **Route:** `/delivery/view/<delivery_id>`
- **Features:**
  - Google Maps integration for tracking
  - Location history
  - Status timeline
  - Customer can view their own deliveries

#### 5.4 Update Delivery Status
- **Route:** `/delivery/update-status/<delivery_id>` (POST)
- **Valid Statuses:** Pending → Assigned → In Transit → Out for Delivery → Delivered/Failed/Returned
- **Process:**
  1. Change status
  2. Add notes
  3. Record status update in DeliveryUpdate
  4. Set timestamps (picked_up_at, delivered_at)
  5. If Delivered: update order status to "Delivered", send notifications

#### 5.5 Update Driver Location
- **Route:** `/delivery/update-location/<delivery_id>` (POST)
- Real-time location tracking for map display

#### 5.6 Track Delivery (Customer View)
- **Route:** `/delivery/track/<delivery_ref>`
- Customers can track their delivery with map

#### 5.7 Orders Ready for Delivery
- **Route:** `/delivery/orders-ready`
- Lists orders pending assignment

---

## 6. PAYMENTS MODULE

**File:** [`project/payments/routes.py`](project/payments/routes.py)

### How It Works:

#### 6.1 Make Payment Page
- **Route:** `/payments`
- **Access:** Admin, Manager, RDC_Staff, Customer
- **Shows:**
  - Outstanding invoices (Pending, Partial, Overdue)
  - Payment form

#### 6.2 Create Invoice
- **Route:** `/payments/invoices/create` (POST)
- **Access:** Admin, Manager, RDC_Staff
- **Process:**
  1. Select customer
  2. Enter total amount
  3. Set due date
  4. Add notes
  5. Generate invoice number (INV-YYYYMMDD-XXXXXX)
  6. Record audit log

#### 6.3 Process Payment
- **Route:** `/payments/process` (POST)
- **Access:** Admin, Manager, RDC_Staff, Customer
- **Process:**
  1. Select invoice
  2. Enter payment amount (cannot exceed balance)
  3. Select payment method (Credit Card, Debit Card, Bank Transfer, Mobile Payment, Cash)
  4. Enter payment details (card last 4 digits, bank name, mobile number)
  5. Generate payment reference (PAY-YYYYMMDD-XXXXXX)
  6. Generate transaction ID
  7. Update invoice status (recalculate balance)
  8. Record audit log

#### 6.4 Payment History
- **Route:** `/payments/history`
- **Features:**
  - Filter by status, method
  - Search by reference, invoice, transaction ID
  - Date range filter
  - Shows totals (collected, pending, failed)

#### 6.5 View Receipt
- **Route:** `/payments/receipt/<payment_id>`
- Display payment receipt details

#### 6.6 Cancel Invoice
- **Route:** `/payments/invoices/<invoice_id>/cancel`
- Only if no payments made

#### 6.7 Refund Payment
- **Route:** `/payments/<payment_id>/refund`
- Only completed payments can be refunded
- Updates invoice status accordingly

---

## 7. INVOICES MODULE

**File:** [`project/invoices/routes.py`](project/invoices/routes.py)

### How It Works:

#### 7.1 Invoice List
- **Route:** `/invoices`
- **Access:** Admin, Manager, RDC_Staff, Customer
- **Features:**
  - View all invoices
  - Filter by status, search
  - Date range filter
  - Shows totals (amount, paid, outstanding)
  - Customers see only their invoices

#### 7.2 Create Invoice with Line Items
- **Route:** `/invoices/create` (POST)
- **Access:** Admin, Manager, RDC_Staff
- **Process:**
  1. Select customer
  2. Add multiple line items:
     - Description
     - Quantity
     - Unit price
     - Optional: link to product
  3. Set due date
  4. Add notes
  5. Auto-calculate totals
  6. Create Invoice and InvoiceItem records

#### 7.3 View Invoice
- **Route:** `/invoices/<invoice_id>`
- Shows invoice details with line items and payment history

#### 7.4 Cancel Invoice
- **Route:** `/invoices/<invoice_id>/cancel`
- Only if no payments made

---

## 8. DRIVERS MODULE

**File:** [`project/drivers/routes.py`](project/drivers/routes.py)

### How It Works:

#### 8.1 List Drivers
- **Route:** `/drivers`
- **Shows:** All drivers with name and phone

#### 8.2 Add Driver
- **Route:** `/drivers/add` (POST)
- Fields: Name, Phone

#### 8.3 Edit Driver
- **Route:** `/drivers/edit/<driver_id>` (POST)

#### 8.4 Delete Driver
- **Route:** `/drivers/delete/<driver_id>`

---

## 9. VEHICLES MODULE

**File:** [`project/vehicles/routes.py`](project/vehicles/routes.py)

### How It Works:

#### 9.1 List Vehicles
- **Route:** `/vehicles`
- **Shows:** All vehicles with details

#### 9.2 Add Vehicle
- **Route:** `/vehicles/add` (POST)
- Fields: Name, Type, Plate Number, Capacity

#### 9.3 Edit Vehicle
- **Route:** `/vehicles/edit/<vehicle_id>` (POST)

#### 9.4 Delete Vehicle
- **Route:** `/vehicles/delete/<vehicle_id>`

---

## 10. REPORTS MODULE

**File:** [`project/reports/routes.py`](project/reports/routes.py)

### How It Works:

#### 10.1 Access Control
- **Only Admin and Manager can access reports**
- Implemented via `@reports.before_request` decorator

#### 10.2 Sales Report
- **Route:** `/reports/sales`
- **Features:**
  - Date filters (week, month, quarter, year, custom)
  - Filter by RDC
  - Shows:
    - Total orders and revenue
    - Orders by status
    - Sales trends over time
    - Top selling products
  - Export to PDF

#### 10.3 Inventory Report
- **Route:** `/reports/inventory`
- **Features:**
  - Filter by RDC, category
  - Show low-stock items only
  - Shows:
    - Total items, low stock count, out of stock count
    - Total inventory value
    - Category breakdown
    - Recent stock movements (last 30 days)
    - Transfer status summary

#### 10.4 Delivery Report
- **Route:** `/reports/delivery`
- **Features:**
  - Date filters
  - Shows:
    - Total deliveries by status
    - On-time delivery rate
    - Deliveries by status breakdown
    - Driver performance stats
    - Daily delivery trends

#### 10.5 Export Functionality
- **Route:** `/export/sales/pdf`
- Generates PDF reports using ReportLab
- Includes summary tables, charts data

---

## 11. DASHBOARD MODULE

**File:** [`project/dashboard/routes.py`](project/dashboard/routes.py)

### How It Works:

#### 11.1 Main Dashboard
- **Route:** `/dashboard`
- **Shows role-specific data:**
  - Admin/Manager: All features
  - RDC_Staff: Orders, Inventory
  - Logistics: Deliveries
  - Customer: Own orders, deliveries

#### 11.2 Dashboard Data API
- **Route:** `/dashboard/data`
- Returns JSON with:
  - Order statistics
  - Delivery statistics
  - Revenue data
  - Low stock alerts
  - Recent orders chart data
  - Top products

#### 11.3 Dashboard Stats API
- **Route:** `/dashboard/stats`
- Quick stats: today's orders/deliveries, monthly revenue, pending counts

---

## 12. ADMINISTRATION MODULE

**File:** [`project/administration/routes.py`](project/administration/routes.py)

### How It Works:

#### 12.1 User Management
- **Routes:**
  - `/admin/users` - List all users
  - `/admin/users/add` - Create user
  - `/admin/users/<id>/edit` - Edit user
  - `/admin/users/<id>/delete` - Delete user
  - `/admin/users/<id>/view` - View details
  - `/admin/users/<id>/change-password` - Reset password

#### 12.2 Role Management
- **Routes:**
  - `/admin/roles` - List roles
  - `/admin/roles/add` - Create role
  - `/admin/roles/<id>/edit` - Edit role
  - `/admin/roles/<id>/delete` - Delete role (if no users assigned)

---

## 13. Key Data Models

| Model | Description |
|-------|-------------|
| User | System users with authentication |
| Role | User roles/permissions |
| Customer | Customer-specific data |
| RDC | Regional Distribution Centers |
| Category | Product categories |
| Product | Items for sale |
| Inventory | Stock levels per RDC |
| Order | Customer orders |
| OrderItem | Line items in orders |
| Delivery | Delivery tracking |
| Invoice | Customer invoices |
| Payment | Payment records |
| Driver | Delivery drivers |
| Vehicle | Delivery vehicles |
| StockTransfer | Inter-RDC transfers |
| StockMovement | Stock audit trail |
| StockAlert | Low stock alerts |
| Notification | User notifications |

---

## 14. Security Features

1. **Password Hashing** - Werkzeug's secure hashing
2. **Session Management** - Flask-Login
3. **Role-Based Access** - Decorators protect routes
4. **Form Validation** - WTForms
5. **SQL Injection Prevention** - SQLAlchemy ORM
6. **CSRF Protection** - Flask-WTF tokens
7. **Audit Logging** - Payment and stock movements tracked

---

## 15. Complete Route Reference

| Module | Route | Description |
|--------|-------|-------------|
| Auth | `/auth/login` | Login |
| Auth | `/auth/logout` | Logout |
| Auth | `/auth/signup` | Registration |
| Admin | `/admin/users` | User list |
| Admin | `/admin/users/add` | Create user |
| Admin | `/admin/roles` | Role list |
| Dashboard | `/dashboard` | Main dashboard |
| Orders | `/orders/products` | Browse products |
| Orders | `/orders/cart` | Shopping cart |
| Orders | `/orders/checkout` | Place order |
| Orders | `/orders/history` | Order history |
| Inventory | `/inventory` | View stock |
| Inventory | `/inventory/add-stock` | Adjust stock |
| Inventory | `/inventory/transfers` | Transfer stock |
| Delivery | `/delivery` | Delivery dashboard |
| Delivery | `/delivery/assign/<id>` | Assign delivery |
| Delivery | `/delivery/view/<id>` | View delivery |
| Delivery | `/delivery/track/<ref>` | Track delivery |
| Payments | `/payments` | Make payment |
| Payments | `/payments/history` | Payment history |
| Invoices | `/invoices` | Invoice list |
| Invoices | `/invoices/<id>` | View invoice |
| Drivers | `/drivers` | Driver list |
| Vehicles | `/vehicles` | Vehicle list |
| Reports | `/reports` | Reports dashboard |
| Reports | `/reports/sales` | Sales report |
| Reports | `/reports/inventory` | Inventory report |
| Reports | `/reports/delivery` | Delivery report |

---

*Generated from ISDN codebase analysis*
