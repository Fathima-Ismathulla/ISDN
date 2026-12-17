from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_user, logout_user, login_required, current_user
from project.auth.forms import LoginForm, SignupForm
from project.models import db, User, Customer, Role
from datetime import datetime

auth = Blueprint('auth', __name__, url_prefix='/auth')

@auth.route('/login', methods=['GET', 'POST'])
def login():
    form = LoginForm()
    if request.method == 'POST':
        if form.validate_on_submit():
            username = form.username.data
            password = form.password.data
            
            # Find user by username
            user = User.query.filter_by(username=username).first()
            
            # Check if user exists and password is correct
            if user and user.check_password(password):
                login_user(user)
                flash('Login successful!', 'success')
                return redirect(url_for('dashboard.index'))
            else:
                flash('Invalid username or password', 'danger')
        else:
            flash('Please fill in all fields correctly', 'danger')
    
    return render_template('auth/login.html', form=form)

@auth.route('/signup', methods=['GET', 'POST'])
def signup():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard.index'))
    
    form = SignupForm()
    if request.method == 'POST':
        if form.validate_on_submit():
            username = form.username.data
            
            # Check if username already exists
            existing_user = User.query.filter_by(username=username).first()
            if existing_user:
                flash('Username already exists. Please choose a different username.', 'danger')
            else:
                # Create new user
                user = User(
                    username=username,
                    full_name=form.full_name.data,
                    dob=form.dob.data,
                    contact=form.contact.data,
                    role_id=form.role_id.data,
                    emp_id=f'EMP{User.query.count() + 1:04d}',
                    emp_status='Active',
                    joined_date=datetime.now().date()
                )
                user.set_password(form.password.data)
                db.session.add(user)
                db.session.flush()  # Get the user ID
                
                # If role is Customer, create customer record
                role = Role.query.get(form.role_id.data)
                if role and role.role_name == 'Customer':
                    customer = Customer(
                        user_id=user.id,
                        phone=form.contact.data
                    )
                    db.session.add(customer)
                
                db.session.commit()
                
                flash('Account created successfully! Please login.', 'success')
                return redirect(url_for('auth.login'))
        else:
            flash('Please fill in all fields correctly', 'danger')
    
    return render_template('auth/signup.html', form=form)

@auth.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('auth.login'))
