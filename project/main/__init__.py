from flask import Blueprint, render_template, redirect, url_for, jsonify
from flask_login import login_required, current_user
from project.models import db, Notification

main = Blueprint('main', __name__)

@main.route('/')
def index():
    return redirect(url_for('auth.login'))

@main.route('/notifications/mark-read/<int:notification_id>', methods=['POST'])
@login_required
def mark_notification_read(notification_id):
    """Mark a single notification as read"""
    notification = Notification.query.filter_by(
        notification_id=notification_id,
        user_id=current_user.id
    ).first()
    if notification:
        notification.is_read = True
        notification.read_at = db.func.now()
        db.session.commit()
    return jsonify({'success': True})

@main.route('/notifications/mark-all-read', methods=['POST'])
@login_required
def mark_all_notifications_read():
    """Mark all notifications as read"""
    Notification.query.filter_by(
        user_id=current_user.id,
        is_read=False
    ).update({
        'is_read': True,
        'read_at': db.func.now()
    })
    db.session.commit()
    return jsonify({'success': True})

@main.route('/notifications')
@login_required
def all_notifications():
    """View all notifications"""
    notifications = Notification.query.filter_by(
        user_id=current_user.id
    ).order_by(Notification.created_at.desc()).all()
    return render_template('partials/base.html', notifications=notifications)
