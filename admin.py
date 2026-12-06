"""Admin blueprint: dashboard, user management, all receipts, activity log."""
import os
import json
import shutil
from functools import wraps
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, current_app
from flask_login import login_required, current_user
from models import get_db, log_activity

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')


def admin_required(f):
    @wraps(f)
    @login_required
    def wrapper(*a, **kw):
        if not current_user.is_admin:
            abort(403)
        return f(*a, **kw)
    return wrapper


def _ip():
    return request.remote_addr or ''


@admin_bp.route('/')
@admin_required
def dashboard():
    conn = get_db()
    q = lambda sql: conn.execute(sql).fetchone()[0]
    stats = {
        'total_users': q('SELECT COUNT(*) FROM users'),
        'active_users': q('SELECT COUNT(*) FROM users WHERE is_banned=0'),
        'banned_users': q('SELECT COUNT(*) FROM users WHERE is_banned=1'),
        'admin_users': q("SELECT COUNT(*) FROM users WHERE role='admin'"),
        'total_eng': q('SELECT COUNT(*) FROM receipts_eng'),
        'total_tr': q('SELECT COUNT(*) FROM receipts_tr'),
        'recent_logins': q("SELECT COUNT(*) FROM activity_log WHERE action='login' AND created_at >= datetime('now','-1 day')"),
        'recent_scans': q("SELECT COUNT(*) FROM activity_log WHERE action LIKE 'scan%' AND created_at >= datetime('now','-1 day')"),
    }
    stats['total_receipts'] = stats['total_eng'] + stats['total_tr']
    top_users = conn.execute('''
        SELECT u.display_name, u.email,
               (SELECT COUNT(*) FROM receipts_eng WHERE user_id=u.id) +
               (SELECT COUNT(*) FROM receipts_tr  WHERE user_id=u.id) AS receipt_count
        FROM users u ORDER BY receipt_count DESC LIMIT 5''').fetchall()
    recent = conn.execute('''
        SELECT a.*, u.display_name FROM activity_log a
        LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 10''').fetchall()
    conn.close()
    return render_template('admin/dashboard.html', stats=stats, top_users=top_users, recent_activity=recent)


@admin_bp.route('/users')
@admin_required
def users():
    q = request.args.get('q', '').strip()
    conn = get_db()
    sql = '''SELECT u.*,
               (SELECT COUNT(*) FROM receipts_eng WHERE user_id=u.id) +
               (SELECT COUNT(*) FROM receipts_tr  WHERE user_id=u.id) AS receipt_count
             FROM users u'''
    params = ()
    if q:
        sql += ' WHERE u.email LIKE ? OR u.display_name LIKE ?'
        params = (f'%{q}%', f'%{q}%')
    rows = conn.execute(sql + ' ORDER BY u.id', params).fetchall()
    conn.close()
    return render_template('admin/users.html', users=rows, q=q)


def _target(uid):
    conn = get_db()
    row = conn.execute('SELECT * FROM users WHERE id=?', (uid,)).fetchone()
    conn.close()
    if not row:
        abort(404)
    return row


@admin_bp.route('/users/<int:uid>/ban', methods=['POST'])
@admin_required
def toggle_ban(uid):
    if uid == current_user.id:
        flash('You cannot ban yourself.', 'error')
        return redirect(url_for('admin.users'))
    t = _target(uid)
    new = 0 if t['is_banned'] else 1
    conn = get_db()
    conn.execute('UPDATE users SET is_banned=? WHERE id=?', (new, uid))
    conn.commit(); conn.close()
    log_activity(current_user.id, 'admin_ban' if new else 'admin_unban', t['email'], _ip())
    flash(f"{t['email']} {'banned' if new else 'unbanned'}.", 'success')
    return redirect(url_for('admin.users'))


@admin_bp.route('/users/<int:uid>/role', methods=['POST'])
@admin_required
def toggle_role(uid):
    if uid == current_user.id:
        flash('You cannot change your own role.', 'error')
        return redirect(url_for('admin.users'))
    t = _target(uid)
    new = 'user' if t['role'] == 'admin' else 'admin'
    conn = get_db()
    conn.execute('UPDATE users SET role=? WHERE id=?', (new, uid))
    conn.commit(); conn.close()
    log_activity(current_user.id, 'admin_role', f"{t['email']} -> {new}", _ip())
    flash(f"{t['email']} is now {new}.", 'success')
    return redirect(url_for('admin.users'))


@admin_bp.route('/users/<int:uid>/delete', methods=['POST'])
@admin_required
def delete_user(uid):
    if uid == current_user.id:
        flash('You cannot delete yourself.', 'error')
        return redirect(url_for('admin.users'))
    t = _target(uid)
    conn = get_db()
    conn.execute('DELETE FROM users WHERE id=?', (uid,))   # receipts cascade
    conn.commit(); conn.close()
    shutil.rmtree(os.path.join(current_app.config['UPLOAD_FOLDER'], str(uid)), ignore_errors=True)
    log_activity(current_user.id, 'admin_delete_user', t['email'], _ip())
    flash(f"{t['email']} and all their data were deleted.", 'success')
    return redirect(url_for('admin.users'))


@admin_bp.route('/activity')
@admin_required
def activity():
    page = max(1, request.args.get('page', 1, type=int))
    per = 50
    conn = get_db()
    total = conn.execute('SELECT COUNT(*) FROM activity_log').fetchone()[0]
    rows = conn.execute('''SELECT a.*, u.display_name, u.email FROM activity_log a
        LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT ? OFFSET ?''',
        (per, (page - 1) * per)).fetchall()
    conn.close()
    pages = max(1, -(-total // per))
    return render_template('admin/activity.html', rows=rows, page=page, pages=pages, total=total)


@admin_bp.route('/receipts')
@admin_required
def receipts():
    lang = 'tur' if request.args.get('lang') == 'tur' else 'eng'
    table = 'receipts_tr' if lang == 'tur' else 'receipts_eng'
    order = 'r.kayit_tarihi' if lang == 'tur' else 'r.saved_datetime'
    conn = get_db()
    rows = conn.execute(f'''SELECT r.*, u.display_name, u.email FROM {table} r
        JOIN users u ON u.id=r.user_id ORDER BY {order} DESC LIMIT 200''').fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        key = 'urunler' if lang == 'tur' else 'items'
        try:
            d[key] = json.loads(d[key]) if d.get(key) else []
        except Exception:
            d[key] = []
        out.append(d)
    return render_template('admin/receipts.html', rows=out, lang=lang)
