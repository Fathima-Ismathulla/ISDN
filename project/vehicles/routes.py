from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required
from project.models import db, Vehicle

vehicles = Blueprint('vehicles', __name__)

@vehicles.route('/vehicles')
@login_required
def index():
    """Display all vehicles"""
    vehicles = Vehicle.query.all()
    return render_template('vehicles/vehicles.html', vehicles=vehicles)

@vehicles.route('/vehicles/add', methods=['POST'])
@login_required
def add_vehicle():
    """Add a new vehicle"""
    vehicle_name = request.form.get('vehicle_name')
    vehicle_type = request.form.get('vehicle_type')
    plate_number = request.form.get('plate_number')
    capacity = request.form.get('capacity')
    
    new_vehicle = Vehicle(
        vehicle_name=vehicle_name,
        vehicle_type=vehicle_type,
        plate_number=plate_number,
        capacity=capacity
    )
    db.session.add(new_vehicle)
    db.session.commit()
    
    flash('Vehicle added successfully!', 'success')
    return redirect(url_for('vehicles.index'))

@vehicles.route('/vehicles/edit/<int:vehicle_id>', methods=['POST'])
@login_required
def edit_vehicle(vehicle_id):
    """Edit an existing vehicle"""
    vehicle = Vehicle.query.get_or_404(vehicle_id)
    
    vehicle.vehicle_name = request.form.get('vehicle_name')
    vehicle.vehicle_type = request.form.get('vehicle_type')
    vehicle.plate_number = request.form.get('plate_number')
    vehicle.capacity = request.form.get('capacity')
    
    db.session.commit()
    
    flash('Vehicle updated successfully!', 'success')
    return redirect(url_for('vehicles.index'))

@vehicles.route('/vehicles/delete/<int:vehicle_id>')
@login_required
def delete_vehicle(vehicle_id):
    """Delete a vehicle"""
    vehicle = Vehicle.query.get_or_404(vehicle_id)
    
    db.session.delete(vehicle)
    db.session.commit()
    
    flash('Vehicle deleted successfully!', 'success')
    return redirect(url_for('vehicles.index'))
