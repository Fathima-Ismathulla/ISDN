from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required
from project.models import db, Driver

drivers = Blueprint('drivers', __name__)

@drivers.route('/drivers')
@login_required
def index():
    """Display all drivers"""
    drivers = Driver.query.all()
    return render_template('drivers/driver.html', drivers=drivers)

@drivers.route('/drivers/add', methods=['POST'])
@login_required
def add_driver():
    """Add a new driver"""
    name = request.form.get('name')
    phone = request.form.get('phone')
    
    new_driver = Driver(name=name, phone=phone)
    db.session.add(new_driver)
    db.session.commit()
    
    flash('Driver added successfully!', 'success')
    return redirect(url_for('drivers.index'))

@drivers.route('/drivers/edit/<int:driver_id>', methods=['POST'])
@login_required
def edit_driver(driver_id):
    """Edit an existing driver"""
    driver = Driver.query.get_or_404(driver_id)
    
    driver.name = request.form.get('name')
    driver.phone = request.form.get('phone')
    
    db.session.commit()
    
    flash('Driver updated successfully!', 'success')
    return redirect(url_for('drivers.index'))

@drivers.route('/drivers/delete/<int:driver_id>')
@login_required
def delete_driver(driver_id):
    """Delete a driver"""
    driver = Driver.query.get_or_404(driver_id)
    
    db.session.delete(driver)
    db.session.commit()
    
    flash('Driver deleted successfully!', 'success')
    return redirect(url_for('drivers.index'))
