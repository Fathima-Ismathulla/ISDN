"""
IslandLink Sales Distribution Network (ISDN)
Flask Application Factory and Configuration
"""
import os
import logging
from flask import Flask, render_template, redirect, url_for, flash, request
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, login_user, login_required, logout_user, current_user
from flask_mail import Mail
from dotenv import load_dotenv

# Load environment variables
load_dotenv(os.path.join(os.path.dirname(__file__), '.env'))

# Initialize extensions
from project.models import db
login_manager = LoginManager()
mail = Mail()

def create_app():
    """Application Factory Pattern"""
    app = Flask(__name__)
    
    # Configure logging
    logging.basicConfig(
        level=logging.DEBUG,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    # Configuration
    app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'isdn-secret-key-2025')
    app.config['SQLALCHEMY_DATABASE_URI'] = f"mysql+pymysql://{os.getenv('DB_USER')}:{os.getenv('DB_PASSWORD')}@{os.getenv('DB_HOST')}/{os.getenv('DB_NAME')}"
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    
    # Mail configuration
    app.config['MAIL_SERVER'] = os.getenv('MAIL_SERVER', 'smtp.gmail.com')
    app.config['MAIL_PORT'] = int(os.getenv('MAIL_PORT', 587))
    app.config['MAIL_USE_TLS'] = os.getenv('MAIL_USE_TLS', 'True') == 'True'
    app.config['MAIL_USERNAME'] = os.getenv('MAIL_USERNAME')
    app.config['MAIL_PASSWORD'] = os.getenv('MAIL_PASSWORD')
    
    # Initialize extensions
    db.init_app(app)
    login_manager.init_app(app)
    mail.init_app(app)
    
    # Login manager configuration
    login_manager.login_view = 'auth.login'
    login_manager.login_message = 'Please log in to access this page.'
    
    @login_manager.user_loader
    def load_user(user_id):
        from project.models import User
        return User.query.get(int(user_id))
    
    # Register blueprints
    from project.main import main
    from project.auth.routes import auth
    from project.drivers.routes import drivers
    from project.vehicles.routes import vehicles
    from project.inventory.routes import inventory
    from project.administration.routes import admin
    from project.orders.routes import orders
    from project.delivery.routes import delivery
    from project.payments.routes import payments
    from project.invoices.routes import invoices
    from project.reports.routes import reports
    from project.dashboard.routes import dashboard
    app.register_blueprint(main)
    app.register_blueprint(auth)
    app.register_blueprint(drivers)
    app.register_blueprint(vehicles)
    app.register_blueprint(inventory)
    app.register_blueprint(admin)
    app.register_blueprint(orders)
    app.register_blueprint(delivery)
    app.register_blueprint(payments)
    app.register_blueprint(invoices)
    app.register_blueprint(reports)
    app.register_blueprint(dashboard)

    with app.app_context():
        db.create_all()
    
    # Error handlers
    @app.errorhandler(404)
    def not_found(error):
        return render_template('errors/404.html'), 404
    
    @app.errorhandler(500)
    def internal_error(error):
        db.session.rollback()
        return render_template('errors/500.html'), 500
    
    # Context processor for global variables
    @app.context_processor
    def inject_user():
        return dict(
            app_name='IslandLink Sales Distribution Network (ISDN)',
            app_short_name='ISDN'
        )
    
    return app
