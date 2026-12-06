import os
import io
import json
import zipfile
import datetime
from flask import (Flask, render_template, request, jsonify, send_file,
                   send_from_directory, redirect, url_for, abort)
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename
from werkzeug.middleware.proxy_fix import ProxyFix

from extensions import login_manager, csrf, limiter
from models import init_db, User, log_activity
import ocr_engine as ocr

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ALLOWED_EXT = {'png', 'jpg', 'jpeg'}
MAGIC = (b'\x89PNG\r\n\x1a\n', b'\xff\xd8\xff')   # PNG / JPEG signatures

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

def create_app():
    app = Flask(__name__)

    secret = os.environ.get('SECRET_KEY')
    if not secret:
        if os.environ.get('FLASK_ENV') == 'development':
            secret = 'dev-only-insecure-key'
        else:
            raise RuntimeError('SECRET_KEY environment variable is required. '
                               'Generate one: python -c "import secrets;print(secrets.token_hex(32))"')
    app.config.update(
        SECRET_KEY=secret,
        MAX_CONTENT_LENGTH=16 * 1024 * 1024,
        UPLOAD_FOLDER=os.environ.get('UPLOAD_FOLDER', os.path.join(BASE_DIR, 'uploads')),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.environ.get('COOKIE_SECURE', '0') == '1',
        REMEMBER_COOKIE_HTTPONLY=True,
        REMEMBER_COOKIE_SECURE=os.environ.get('COOKIE_SECURE', '0') == '1',
        PERMANENT_SESSION_LIFETIME=datetime.timedelta(days=14),
    )
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

    if os.environ.get('BEHIND_PROXY', '0') == '1':      # Nginx in front
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    csrf.init_app(app)
    limiter.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'

    @login_manager.user_loader
    def load_user(uid):
        try:
            return User.get_by_id(int(uid))
        except (TypeError, ValueError):
            return None

    from auth import auth_bp
    from admin import admin_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    init_db()

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
        resp.headers.setdefault('X-Frame-Options', 'DENY')
        resp.headers.setdefault('Referrer-Policy', 'same-origin')
        return resp

    @app.errorhandler(403)
    def forbidden(e):
        return render_template('error.html', code=403, msg='You do not have access to this page.'), 403

    @app.errorhandler(404)
    def notfound(e):
        return render_template('error.html', code=404, msg='Page not found.'), 404

    @app.errorhandler(413)
    def toolarge(e):
        return jsonify({'error': 'File too large (max 16 MB).'}), 413

    @app.errorhandler(429)
    def ratelimited(e):
        if request.path.startswith('/auth/'):
            return render_template('error.html', code=429, msg='Too many attempts. Please wait a moment.'), 429
        return jsonify({'error': 'Too many requests. Slow down.'}), 429

    # ── helpers ──────────────────────────────────────────────────────────
    def user_dir():
        d = os.path.join(app.config['UPLOAD_FOLDER'], str(current_user.id))
        os.makedirs(d, exist_ok=True)
        return d

    def list_uploads():
        return sorted(f for f in os.listdir(user_dir()) if f.lower().endswith(('png', 'jpg', 'jpeg')))

    def safe_path(fn):
        fn = secure_filename(fn or '')
        if not fn:
            return None
        p = os.path.join(user_dir(), fn)
        return p if os.path.isfile(p) else None

    def ip():
        return request.remote_addr or ''

    # ── pages ────────────────────────────────────────────────────────────
    @app.route('/healthz')
    @limiter.exempt
    def healthz():
        return jsonify({'status': 'ok'})

    @app.route('/')
    @login_required
    def index():
        return render_template('index.html', uploads=list_uploads(), llm_enabled=ocr.groq_available())

    # ── files ────────────────────────────────────────────────────────────
    @app.route('/upload', methods=['POST'])
    @login_required
    def upload_receipt():
        saved = []
        for f in request.files.getlist('file'):
            name = secure_filename(f.filename or '')
            if not name or name.rsplit('.', 1)[-1].lower() not in ALLOWED_EXT:
                continue
            head = f.stream.read(8); f.stream.seek(0)
            if not any(head.startswith(m) for m in MAGIC):
                continue
            base, ext = os.path.splitext(name)
            target, n = os.path.join(user_dir(), name), 1
            while os.path.exists(target):
                target = os.path.join(user_dir(), f'{base}_{n}{ext}'); n += 1
            f.save(target)
            saved.append(os.path.basename(target))
        if not saved:
            return jsonify({'error': 'No valid PNG/JPG files'}), 400
        log_activity(current_user.id, 'upload', f'{len(saved)} file(s)', ip())
        return jsonify({'success': True, 'saved': saved, 'uploads': list_uploads()})

    @app.route('/delete', methods=['POST'])
    @login_required
    def delete_receipt():
        p = safe_path((request.get_json(silent=True) or {}).get('filename'))
        if not p:
            return jsonify({'error': 'Not found'}), 404
        os.remove(p)
        return jsonify({'success': True, 'uploads': list_uploads()})

    @app.route('/uploads/<filename>')
    @login_required
    def serve_upload(filename):
        return send_from_directory(user_dir(), secure_filename(filename))

    # ── scanning ─────────────────────────────────────────────────────────
    def _lang(d):
        return 'tur' if d.get('lang') == 'tur' else 'eng'

    def _scan_one(fn, lang, use_llm):
        p = safe_path(fn)
        if not p:
            return {'filename': fn, 'error': 'File not found'}
        if use_llm:
            raw, st, used = ocr.read_image_with_llm(p, lang=lang)
            parser = 'llm' if used else 'regex_fallback'
        else:
            raw, st = ocr.read_image(p, lang=lang)
            parser = 'regex'
        if st is None:
            return {'filename': fn, 'error': raw}
        return {'filename': fn, 'raw': raw, 'structured': st, 'lang': lang, 'parser': parser}

    def _single(use_llm):
        d = request.get_json(silent=True) or {}
        if not d.get('filename'):
            return jsonify({'error': 'No filename'}), 400
        r = _scan_one(d['filename'], _lang(d), use_llm)
        if 'error' in r:
            return jsonify(r), 404 if r['error'] == 'File not found' else 500
        log_activity(current_user.id, 'scan_llm' if use_llm else 'scan', d['filename'], ip())
        return jsonify({'success': True, **r})

    def _batch(use_llm):
        d = request.get_json(silent=True) or {}
        fns = d.get('filenames', [])
        if not fns or not isinstance(fns, list):
            return jsonify({'error': 'No filenames provided'}), 400
        fns = fns[:30]
        results = [_scan_one(fn, _lang(d), use_llm) for fn in fns]
        log_activity(current_user.id, 'scan_batch_llm' if use_llm else 'scan_batch', f'{len(fns)} file(s)', ip())
        return jsonify({'success': True, 'results': results})

    @app.route('/scan', methods=['POST'])
    @login_required
    @limiter.limit('30 per minute')
    def scan_receipt():
        return _single(False)

    @app.route('/scan_llm', methods=['POST'])
    @login_required
    @limiter.limit('20 per minute')
    def scan_receipt_llm():
        return _single(True)

    @app.route('/scan_batch', methods=['POST'])
    @login_required
    @limiter.limit('6 per minute')
    def scan_batch():
        return _batch(False)

    @app.route('/scan_batch_llm', methods=['POST'])
    @login_required
    @limiter.limit('4 per minute')
    def scan_batch_llm():
        return _batch(True)

    @app.route('/reparse_llm', methods=['POST'])
    @login_required
    @limiter.limit('20 per minute')
    def reparse_llm():
        d = request.get_json(silent=True) or {}
        raw = d.get('raw', '')
        if not raw.strip():
            return jsonify({'error': 'No raw text provided'}), 400
        st, used = ocr.reparse_text_with_llm(raw, _lang(d))
        return jsonify({'success': True, 'structured': st, 'lang': _lang(d),
                        'parser': 'llm' if used else 'regex_fallback'})

    @app.route('/reparse_regex', methods=['POST'])
    @login_required
    def reparse_regex():
        d = request.get_json(silent=True) or {}
        raw = d.get('raw', '')
        if not raw.strip():
            return jsonify({'error': 'No raw text provided'}), 400
        lang = _lang(d)
        st = ocr.parse_turkish_receipt_data(raw) if lang == 'tur' else ocr.parse_receipt_data(raw)
        return jsonify({'success': True, 'structured': st, 'lang': lang, 'parser': 'regex'})

    # ── database (always scoped to current user) ─────────────────────────
    @app.route('/save_to_db', methods=['POST'])
    @login_required
    def save_to_db_route():
        d = request.get_json(silent=True) or {}
        if not d.get('structured'):
            return jsonify({'error': 'No structured data'}), 400
        ocr.save_to_db(d['structured'], current_user.id, _lang(d), d.get('raw', ''))
        log_activity(current_user.id, 'save_receipt', _lang(d), ip())
        return jsonify({'success': True})

    @app.route('/save_batch', methods=['POST'])
    @login_required
    def save_batch():
        recs = (request.get_json(silent=True) or {}).get('records', [])
        if not recs:
            return jsonify({'error': 'No records'}), 400
        saved, errors = 0, []
        for r in recs[:100]:
            try:
                ocr.save_to_db(r.get('structured', {}), current_user.id, _lang(r), r.get('raw', ''))
                saved += 1
            except Exception as e:
                errors.append(str(e))
        log_activity(current_user.id, 'save_receipt', f'batch {saved}', ip())
        return jsonify({'success': True, 'saved': saved, 'errors': errors})

    @app.route('/db_records')
    @login_required
    def db_records():
        return jsonify(ocr.get_records(current_user.id, 'tur' if request.args.get('lang') == 'tur' else 'eng'))

    @app.route('/delete_record', methods=['POST'])
    @login_required
    def delete_record():
        d = request.get_json(silent=True) or {}
        if not d.get('id'):
            return jsonify({'error': 'No ID'}), 400
        if not ocr.delete_record(d['id'], current_user.id, _lang(d)):
            return jsonify({'error': 'Not found'}), 404
        log_activity(current_user.id, 'delete_receipt', str(d['id']), ip())
        return jsonify({'success': True})

    # ── exports ──────────────────────────────────────────────────────────
    @app.route('/export_files', methods=['POST'])
    @login_required
    def export_files():
        recs = (request.get_json(silent=True) or {}).get('records', [])
        if not recs:
            return jsonify({'error': 'No records to export'}), 400
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
            for r in recs:
                base = secure_filename(os.path.splitext(r.get('filename', 'receipt'))[0]) or 'receipt'
                zf.writestr(f'{base}_raw.txt', r.get('raw', ''))
                zf.writestr(f'{base}_data.json', json.dumps(r.get('structured', {}), indent=4, ensure_ascii=False))
        buf.seek(0)
        ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        return send_file(buf, as_attachment=True, download_name=f'receipts_export_{ts}.zip',
                         mimetype='application/zip')

    @app.route('/export_excel')
    @login_required
    def export_excel():
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        lang = 'tur' if request.args.get('lang') == 'tur' else 'eng'
        rows = ocr.get_records(current_user.id, lang)
        if lang == 'tur':
            headers = ['ID', 'Şirket Adı', 'VKN', 'Tarih', 'Saat', 'Fiş No', 'Ürünler', 'Toplam KDV', 'Toplam Tutar', 'Kayıt Tarihi']
            widths = [6, 22, 14, 14, 10, 12, 50, 12, 14, 22]
        else:
            headers = ['ID', 'Company Name', 'Date', 'Items', 'Subtotal', 'Tax', 'Gratuity', 'Total', 'Saved At']
            widths = [6, 22, 14, 50, 12, 10, 12, 12, 22]
        wb = openpyxl.Workbook(); ws = wb.active
        ws.title = 'Turkish Receipts' if lang == 'tur' else 'English Receipts'
        thin = Border(
            left=Side(style='thin'), right=Side(style='thin'), top=Side(style='thin'), bottom=Side(style='thin'))
        for ci, h in enumerate(headers, 1):
            c = ws.cell(row=1, column=ci, value=h)
            c.font = Font(bold=True, color='E0C97F'); c.border = thin
            c.fill = PatternFill(start_color='1A1A2E', end_color='1A1A2E', fill_type='solid')
            c.alignment = Alignment(horizontal='center')
        for ri, r in enumerate(rows, 2):
            if lang == 'tur':
                items = '; '.join(f"{i.get('ad','')} %{i.get('kdv_oran','')} {i.get('fiyat','')}" for i in r['urunler'])
                vals = [r['id'], r['sirket_adi'], r['vkn'], r['tarih'], r['saat'], r['fis_no'], items,
                        r['toplam_kdv'], r['toplam_tutar'], r['kayit_tarihi']]
            else:
                items = '; '.join(f"{i.get('qty','?')}x {i.get('name','?')} ${i.get('price','?')}" for i in r['items'])
                vals = [r['id'], r['company_name'], r['date'], items, r['subtotal'], r['tax'],
                        r['gratuity'], r['total'], r['saved_datetime']]
            for ci, v in enumerate(vals, 1):
                ws.cell(row=ri, column=ci, value=v).border = thin
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
        buf = io.BytesIO(); wb.save(buf); buf.seek(0)
        return send_file(buf, as_attachment=True,
                         download_name='receipts_tr.xlsx' if lang == 'tur' else 'receipts_eng.xlsx',
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')

    return app


app = create_app()

if __name__ == '__main__':
    app.run(debug=False, host='127.0.0.1', port=5000)
