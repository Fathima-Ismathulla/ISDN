from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from project.models import db, User, Role
from project.administration.forms import UserForm, UserEditForm, ChangePasswordForm, RoleForm, UserSearchForm
from datetime import datetime
from functools import wraps

admin = Blueprint('admin', __name__, url_prefix='/admin')


def admin_required(f):
    """Decorator to ensure user has Admin role"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated:
            flash('Please log in to access this page.', 'warning')
            return redirect(url_for('auth.login'))
        if current_user.role.role_name != 'Admin':
            flash('You do not have permission to access this page.', 'danger')
            return redirect(url_for('main.dashboard'))
        return f(*args, **kwargs)
    return decorated_function


@admin.route('/users')
@login_required
@admin_required
def users():
    """List all users with optional search and filters"""
    search_form = UserSearchForm()
    
    # Get filter parameters
    search_query = request.args.get('search', '')
    role_filter = request.args.get('role_filter', type=int)
    status_filter = request.args.get('status_filter', '')
    
    # Build query
    query = User.query
    
    if search_query:
        query = query.filter(
            (User.full_name.ilike(f'%{search_query}%')) |
            (User.username.ilike(f'%{search_query}%')) |
            (User.emp_id.ilike(f'%{search_query}%')) |
            (User.email.ilike(f'%{search_query}%'))
        )
    
    if role_filter and role_filter != 0:
        query = query.filter(User.role_id == role_filter)
    
    if status_filter:
        query = query.filter(User.emp_status == status_filter)
    
    # Order by most recent first
    users_list = query.order_by(User.id.desc()).all()
    
    return render_template('administration/users.html', 
                           users=users_list, 
                           search_form=search_form,
                           search_query=search_query,
                           role_filter=role_filter,
                           status_filter=status_filter)


@admin.route('/users/add', methods=['GET', 'POST'])
@login_required
@admin_required
def add_user():
    """Create a new user"""
    form = UserForm()
    
    if request.method == 'POST':
        if form.validate_on_submit():
            # Check if username already exists
            existing_user = User.query.filter_by(username=form.username.data).first()
            if existing_user:
                flash('Username already exists. Please choose a different username.', 'danger')
                return render_template('administration/add_user.html', form=form)
            
            # Check if emp_id already exists
            existing_emp = User.query.filter_by(emp_id=form.emp_id.data).first()
            if existing_emp:
                flash('Employee ID already exists.', 'danger')
                return render_template('administration/add_user.html', form=form)
            
            # Create new user
            new_user = User(
                emp_id=form.emp_id.data,
                full_name=form.full_name.data,
                dob=form.dob.data,
                contact=form.contact.data,
                username=form.username.data,
                email=form.email.data if form.email.data else None,
                gender=form.gender.data if form.gender.data else None,
                role_id=form.role_id.data,
                emp_status=form.emp_status.data,
                joined_date=datetime.now().date()
            )
            new_user.set_password(form.password.data)
            
            # Save to database
            db.session.add(new_user)
            db.session.commit()
            
            flash(f'User "{new_user.full_name}" has been created successfully!', 'success')
            return redirect(url_for('admin.users'))
        else:
            flash('Please fill in all required fields correctly.', 'danger')
    
    return render_template('administration/add_user.html', form=form)


@admin.route('/users/<int:user_id>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_user(user_id):
    """Edit an existing user"""
    user = User.query.get_or_404(user_id)
    form = UserEditForm(obj=user)
    
    # Store user_id for validation
    form.user_id = user_id
    
    if request.method == 'POST':
        if form.validate_on_submit():
            # Check if username already exists (excluding current user)
            existing_user = User.query.filter(User.username == form.username.data, User.id != user_id).first()
            if existing_user:
                flash('Username already exists. Please choose a different username.', 'danger')
                return render_template('administration/edit_user.html', form=form, user=user)
            
            # Check if emp_id already exists (excluding current user)
            existing_emp = User.query.filter(User.emp_id == form.emp_id.data, User.id != user_id).first()
            if existing_emp:
                flash('Employee ID already exists.', 'danger')
                return render_template('administration/edit_user.html', form=form, user=user)
            
            # Update user fields
            user.emp_id = form.emp_id.data
            user.full_name = form.full_name.data
            user.dob = form.dob.data
            user.contact = form.contact.data
            user.username = form.username.data
            user.email = form.email.data if form.email.data else None
            user.gender = form.gender.data if form.gender.data else None
            user.role_id = form.role_id.data
            user.emp_status = form.emp_status.data
            
            db.session.commit()
            
            flash(f'User "{user.full_name}" has been updated successfully!', 'success')
            return redirect(url_for('admin.users'))
        else:
            flash('Please fill in all required fields correctly.', 'danger')
    
    return render_template('administration/edit_user.html', form=form, user=user)


@admin.route('/users/<int:user_id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_user(user_id):
    """Delete a user"""
    user = User.query.get_or_404(user_id)
    
    # Prevent deleting yourself
    if user.id == current_user.id:
        flash('You cannot delete your own account.', 'danger')
        return redirect(url_for('admin.users'))
    
    user_name = user.full_name
    
    db.session.delete(user)
    db.session.commit()
    
    flash(f'User "{user_name}" has been deleted successfully!', 'success')
    return redirect(url_for('admin.users'))


@admin.route('/users/<int:user_id>/change-password', methods=['GET', 'POST'])
@login_required
@admin_required
def change_password(user_id):
    """Change a user's password"""
    user = User.query.get_or_404(user_id)
    form = ChangePasswordForm()
    
    if request.method == 'POST':
        if form.validate_on_submit():
            user.set_password(form.password.data)
            db.session.commit()
            
            flash(f'Password for "{user.full_name}" has been changed successfully!', 'success')
            return redirect(url_for('admin.users'))
        else:
            flash('Please fill in all fields correctly.', 'danger')
    
    return render_template('administration/change_password.html', form=form, user=user)


@admin.route('/users/<int:user_id>/view')
@login_required
@admin_required
def view_user(user_id):
    """View user details"""
    user = User.query.get_or_404(user_id)
    return render_template('administration/view_user.html', user=user)


# Role Management Routes

@admin.route('/roles')
@login_required
@admin_required
def roles():
    """List all roles"""
    roles_list = Role.query.order_by(Role.role_id).all()
    return render_template('administration/roles.html', roles=roles_list)


@admin.route('/roles/add', methods=['GET', 'POST'])
@login_required
@admin_required
def add_role():
    """Create a new role"""
    form = RoleForm()
    
    if request.method == 'POST':
        if form.validate_on_submit():
            # Check if role already exists
            existing_role = Role.query.filter_by(role_name=form.role_name.data).first()
            if existing_role:
                flash('Role already exists.', 'danger')
                return render_template('administration/add_role.html', form=form)
            
            # Create new role
            new_role = Role(role_name=form.role_name.data)
            
            db.session.add(new_role)
            db.session.commit()
            
            flash(f'Role "{new_role.role_name}" has been created successfully!', 'success')
            return redirect(url_for('admin.roles'))
        else:
            flash('Please fill in all required fields correctly.', 'danger')
    
    return render_template('administration/add_role.html', form=form)


@admin.route('/roles/<int:role_id>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_role(role_id):
    """Edit an existing role"""
    role = Role.query.get_or_404(role_id)
    form = RoleForm(obj=role)
    
    # Store role_id for validation
    form.role_id = role_id
    
    if request.method == 'POST':
        if form.validate_on_submit():
            # Check if role already exists (excluding current role)
            existing_role = Role.query.filter(Role.role_name == form.role_name.data, Role.role_id != role_id).first()
            if existing_role:
                flash('Role already exists.', 'danger')
                return render_template('administration/edit_role.html', form=form, role=role)
            
            # Update role
            role.role_name = form.role_name.data
            
            db.session.commit()
            
            flash(f'Role "{role.role_name}" has been updated successfully!', 'success')
            return redirect(url_for('admin.roles'))
        else:
            flash('Please fill in all required fields correctly.', 'danger')
    
    return render_template('administration/edit_role.html', form=form, role=role)


@admin.route('/roles/<int:role_id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_role(role_id):
    """Delete a role"""
    role = Role.query.get_or_404(role_id)
    
    # Check if role has users
    if role.users:
        flash(f'Cannot delete role "{role.role_name}" as it has {len(role.users)} associated users.', 'danger')
        return redirect(url_for('admin.roles'))
    
    role_name = role.role_name
    
    db.session.delete(role)
    db.session.commit()
    
    flash(f'Role "{role_name}" has been deleted successfully!', 'success')
    return redirect(url_for('admin.roles'))
