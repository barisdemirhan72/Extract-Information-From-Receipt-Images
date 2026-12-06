"""Authentication blueprint: register / login / logout."""
import re
from urllib.parse import urlparse
from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_user, logout_user, login_required, current_user
from models import User, get_db, log_activity
from extensions import limiter

auth_bp = Blueprint('auth', __name__, url_prefix='/auth')
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def _safe_next(target):
    """Only allow relative redirects (prevents open-redirect attacks)."""
    if not target:
        return None
    p = urlparse(target)
    return target if not p.netloc and not p.scheme and target.startswith('/') and not target.startswith('//') else None


@auth_bp.route('/register', methods=['GET', 'POST'])
@limiter.limit('10 per hour', methods=['POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        name = request.form.get('display_name', '').strip()
        pw = request.form.get('password', '')
        pw2 = request.form.get('confirm_password', '')
        error = None
        if not EMAIL_RE.match(email) or len(email) > 254:
            error = 'Please enter a valid email address.'
        elif not 2 <= len(name) <= 50:
            error = 'Display name must be 2–50 characters.'
        elif len(pw) < 8:
            error = 'Password must be at least 8 characters.'
        elif len(pw) > 128:
            error = 'Password is too long.'
        elif pw != pw2:
            error = 'Passwords do not match.'
        elif User.get_by_email(email):
            error = 'An account with this email already exists.'
        if error:
            flash(error, 'error')
            return render_template('register.html', email=email, display_name=name), 400
        role = 'admin' if User.count() == 0 else 'user'   # first user bootstraps the admin
        user = User.create(email, name, pw, role)
        login_user(user)
        log_activity(user.id, 'register', f'role={role}', request.remote_addr or '')
        flash('Welcome! Your account has been created.', 'success')
        return redirect(url_for('index'))
    return render_template('register.html')


@auth_bp.route('/login', methods=['GET', 'POST'])
@limiter.limit('10 per minute', methods=['POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        pw = request.form.get('password', '')
        user = User.get_by_email(email)
        if not user or not user.check_password(pw):
            log_activity(user.id if user else None, 'login_failed', email, request.remote_addr or '')
            flash('Invalid email or password.', 'error')
            return render_template('login.html', email=email), 401
        if user.is_banned:
            log_activity(user.id, 'login_blocked', 'banned', request.remote_addr or '')
            flash('This account has been suspended. Contact an administrator.', 'error')
            return render_template('login.html', email=email), 403
        login_user(user, remember=bool(request.form.get('remember')))
        conn = get_db()
        conn.execute('UPDATE users SET last_login=CURRENT_TIMESTAMP WHERE id=?', (user.id,))
        conn.commit(); conn.close()
        log_activity(user.id, 'login', '', request.remote_addr or '')
        return redirect(_safe_next(request.args.get('next')) or url_for('index'))
    return render_template('login.html')


@auth_bp.route('/logout', methods=['POST'])
@login_required
def logout():
    log_activity(current_user.id, 'logout', '', request.remote_addr or '')
    logout_user()
    flash('You have been signed out.', 'success')
    return redirect(url_for('auth.login'))
