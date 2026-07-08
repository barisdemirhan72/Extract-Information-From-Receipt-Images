from flask import Flask, render_template, request, jsonify, send_file, send_from_directory
import os, json, sqlite3, io, zipfile, datetime

try:
    import ocr_engine as ocr
    OCR_AVAILABLE = True
except ImportError as _e:
    print("[WARN] ocr_engine import failed:", _e)
    OCR_AVAILABLE = False

app = Flask(__name__)

BASE_DIR      = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
EXPORT_FOLDER = os.path.join(BASE_DIR, 'exports')
DB_PATH       = os.path.join(BASE_DIR, 'receipts.db')

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(EXPORT_FOLDER, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

ALLOWED = {'png', 'jpg', 'jpeg'}

# ── helpers ───────────────────────────────────────────────────────────────────
def allowed(f): return '.' in f and f.rsplit('.', 1)[1].lower() in ALLOWED
def get_db():
    c = sqlite3.connect(DB_PATH); c.row_factory = sqlite3.Row; return c
def list_uploads():
    return sorted(f for f in os.listdir(UPLOAD_FOLDER) if f.lower().endswith(('png','jpg','jpeg')))

# ── DB init ───────────────────────────────────────────────────────────────────
if OCR_AVAILABLE:
    ocr.init_db()
else:
    conn = get_db()
    conn.executescript('''
        CREATE TABLE IF NOT EXISTS receipts_eng (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name TEXT, date TEXT, items TEXT,
            subtotal REAL, tax REAL, gratuity REAL, total REAL,
            saved_datetime TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS receipts_tr (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sirket_adi TEXT, vkn TEXT, tarih TEXT, saat TEXT, fis_no TEXT,
            urunler TEXT, toplam_kdv REAL, toplam_tutar REAL, raw_text TEXT,
            kayit_tarihi TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
    ''')
    conn.commit(); conn.close()

#  PAGES
@app.route('/')
def index():
    return render_template('index.html', uploads=list_uploads(), ocr_available=OCR_AVAILABLE)

#  FILE MANAGEMENT
@app.route('/upload', methods=['POST'])
def upload_receipt():
    files = request.files.getlist('file')
    saved = []
    for file in files:
        if file and allowed(file.filename):
            path = os.path.join(UPLOAD_FOLDER, file.filename)
            file.save(path)
            saved.append(file.filename)
    if saved:
        return jsonify({'success': True, 'saved': saved, 'uploads': list_uploads()})
    return jsonify({'error': 'No valid files'}), 400

@app.route('/delete', methods=['POST'])
def delete_receipt():
    fn = (request.get_json() or {}).get('filename')
    if not fn: return jsonify({'error': 'No filename'}), 400
    path = os.path.join(UPLOAD_FOLDER, fn)
    if os.path.exists(path):
        os.remove(path)
        return jsonify({'success': True, 'uploads': list_uploads()})
    return jsonify({'error': 'Not found'}), 404

@app.route('/uploads/<filename>')
def serve_upload(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)

#  OCR
@app.route('/scan', methods=['POST'])
def scan_receipt():
    """Single receipt scan using the regex parser (fast path, default)."""
    data     = request.get_json() or {}
    filename = data.get('filename')
    lang     = data.get('lang', 'eng')
    if not filename: return jsonify({'error': 'No filename'}), 400
    path = os.path.join(UPLOAD_FOLDER, filename)
    if not os.path.exists(path): return jsonify({'error': 'File not found'}), 404
    if not OCR_AVAILABLE:        return jsonify({'error': 'OCR engine unavailable'}), 500

    raw, structured = ocr.read_image(path, lang=lang)
    if structured is None: return jsonify({'error': raw}), 500
    return jsonify({'success': True, 'raw': raw, 'structured': structured, 'lang': lang, 'parser': 'regex'})


@app.route('/scan_batch', methods=['POST'])
def scan_batch():
    """
    Scan all selected filenames in one call using the regex parser.
    Returns a list of results: [{filename, raw, structured, lang, error?}]
    """
    data      = request.get_json() or {}
    filenames = data.get('filenames', [])
    lang      = data.get('lang', 'eng')
    if not filenames: return jsonify({'error': 'No filenames provided'}), 400
    if not OCR_AVAILABLE: return jsonify({'error': 'OCR engine unavailable'}), 500

    results = []
    for fn in filenames:
        path = os.path.join(UPLOAD_FOLDER, fn)
        if not os.path.exists(path):
            results.append({'filename': fn, 'error': 'File not found'})
            continue
        raw, structured = ocr.read_image(path, lang=lang)
        if structured is None:
            results.append({'filename': fn, 'error': raw})
        else:
            results.append({'filename': fn, 'raw': raw, 'structured': structured, 'lang': lang, 'parser': 'regex'})
    return jsonify({'success': True, 'results': results})


@app.route('/scan_llm', methods=['POST'])
def scan_receipt_llm():
    """
    Single receipt scan: Tesseract OCR (unchanged) + Qwen2-VL-2B-Instruct
    parsing instead of regex. Falls back to regex automatically.
    """
    data     = request.get_json() or {}
    filename = data.get('filename')
    lang     = data.get('lang', 'eng')
    if not filename: return jsonify({'error': 'No filename'}), 400
    path = os.path.join(UPLOAD_FOLDER, filename)
    if not os.path.exists(path): return jsonify({'error': 'File not found'}), 404
    if not OCR_AVAILABLE:        return jsonify({'error': 'OCR engine unavailable'}), 500

    raw, structured, used_llm = ocr.read_image_with_llm(path, lang=lang)
    if structured is None:
        return jsonify({'error': raw}), 500

    return jsonify({
        'success': True,
        'raw': raw,
        'structured': structured,
        'lang': lang,
        'parser': 'llm' if used_llm else 'regex_fallback'
    })


@app.route('/scan_batch_llm', methods=['POST'])
def scan_batch_llm():
    """Batch version of /scan_llm. Same fallback behaviour per-file."""
    data      = request.get_json() or {}
    filenames = data.get('filenames', [])
    lang      = data.get('lang', 'eng')
    if not filenames: return jsonify({'error': 'No filenames provided'}), 400
    if not OCR_AVAILABLE: return jsonify({'error': 'OCR engine unavailable'}), 500

    results = []
    for fn in filenames:
        path = os.path.join(UPLOAD_FOLDER, fn)
        if not os.path.exists(path):
            results.append({'filename': fn, 'error': 'File not found'})
            continue
        raw, structured, used_llm = ocr.read_image_with_llm(path, lang=lang)
        if structured is None:
            results.append({'filename': fn, 'error': raw})
        else:
            results.append({
                'filename': fn, 'raw': raw, 'structured': structured, 'lang': lang,
                'parser': 'llm' if used_llm else 'regex_fallback'
            })
    return jsonify({'success': True, 'results': results})


@app.route('/reparse_llm', methods=['POST'])
def reparse_llm():
    """
    Re-run ONLY the parsing step with Qwen2-VL-2B-Instruct on raw text the
    user already has (e.g. text edited in the Raw OCR Text box). No OCR is
    performed here -- this lets a user fix obvious OCR typos in the raw text
    box and then ask the LLM to re-extract fields from the corrected text,
    which is the main "easier editing" workflow requested.
    """
    data     = request.get_json() or {}
    raw_text = data.get('raw', '')
    lang     = data.get('lang', 'eng')
    if not raw_text.strip(): return jsonify({'error': 'No raw text provided'}), 400
    if not OCR_AVAILABLE:     return jsonify({'error': 'OCR engine unavailable'}), 500

    structured, used_llm = ocr.reparse_text_with_llm(raw_text, lang=lang)
    return jsonify({
        'success': True,
        'structured': structured,
        'lang': lang,
        'parser': 'llm' if used_llm else 'regex_fallback'
    })


@app.route('/reparse_regex', methods=['POST'])
def reparse_regex():
    """
    Re-run ONLY the regex parser on raw text the user already has. Useful
    as the 'undo'/compare counterpart to /reparse_llm.
    """
    data     = request.get_json() or {}
    raw_text = data.get('raw', '')
    lang     = data.get('lang', 'eng')
    if not raw_text.strip(): return jsonify({'error': 'No raw text provided'}), 400
    if not OCR_AVAILABLE:     return jsonify({'error': 'OCR engine unavailable'}), 500

    if lang == 'tur':
        structured = ocr.parse_turkish_receipt_data(raw_text)
    else:
        structured = ocr.parse_receipt_data(raw_text)

    return jsonify({'success': True, 'structured': structured, 'lang': lang, 'parser': 'regex'})


#  DATABASE  (English + Turkish) — unchanged

@app.route('/save_to_db', methods=['POST'])
def save_to_db_route():
    data       = request.get_json() or {}
    structured = data.get('structured')
    lang       = data.get('lang', 'eng')
    raw        = data.get('raw', '')
    if not structured: return jsonify({'error': 'No structured data'}), 400
    try:
        if OCR_AVAILABLE:
            ocr.save_to_db(structured, lang=lang, raw_text=raw)
        else:
            _manual_save(structured, lang, raw)
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/save_batch', methods=['POST'])
def save_batch():
    """Save multiple edited receipts to DB in one call."""
    data    = request.get_json() or {}
    records = data.get('records', [])   # [{structured, lang, raw}, ...]
    if not records: return jsonify({'error': 'No records'}), 400
    saved = 0
    errors = []
    for rec in records:
        try:
            if OCR_AVAILABLE:
                ocr.save_to_db(rec.get('structured', {}),
                               lang=rec.get('lang', 'eng'),
                               raw_text=rec.get('raw', ''))
            else:
                _manual_save(rec.get('structured', {}), rec.get('lang', 'eng'), rec.get('raw', ''))
            saved += 1
        except Exception as e:
            errors.append(str(e))
    return jsonify({'success': True, 'saved': saved, 'errors': errors})


def _manual_save(structured, lang, raw):
    conn = get_db()
    if lang == 'tur':
        conn.execute('''INSERT INTO receipts_tr
            (sirket_adi,vkn,tarih,saat,fis_no,urunler,toplam_kdv,toplam_tutar,raw_text)
            VALUES(?,?,?,?,?,?,?,?,?)''', (
            structured.get('sirket_adi','Bilinmiyor'),
            structured.get('vkn'), structured.get('tarih'), structured.get('saat'),
            structured.get('fis_no'),
            json.dumps(structured.get('urunler',[]), ensure_ascii=False),
            structured.get('toplam_kdv',0.0), structured.get('toplam_tutar',0.0), raw))
    else:
        conn.execute('''INSERT INTO receipts_eng
            (company_name,date,items,subtotal,tax,gratuity,total)
            VALUES(?,?,?,?,?,?,?)''', (
            structured.get('company_name','Unknown'), structured.get('date'),
            json.dumps(structured.get('items',[]), ensure_ascii=False),
            structured.get('subtotal',0.0), structured.get('tax',0.0),
            structured.get('gratuity',0.0), structured.get('total',0.0)))
    conn.commit(); conn.close()


@app.route('/db_records')
def db_records():
    lang = request.args.get('lang', 'eng')
    try:
        conn = get_db()
        if lang == 'tur':
            rows = conn.execute('SELECT * FROM receipts_tr ORDER BY kayit_tarihi DESC').fetchall()
        else:
            rows = conn.execute('SELECT * FROM receipts_eng ORDER BY saved_datetime DESC').fetchall()
        conn.close()
        result = []
        for row in rows:
            r = dict(row)
            key = 'urunler' if lang == 'tur' else 'items'
            try:
                r[key] = json.loads(r[key]) if r.get(key) else []
            except Exception:
                r[key] = []
            result.append(r)
        return jsonify(result)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/delete_record', methods=['POST'])
def delete_record():
    data      = request.get_json() or {}
    record_id = data.get('id')
    lang      = data.get('lang', 'eng')
    if not record_id: return jsonify({'error': 'No ID'}), 400
    try:
        conn  = get_db()
        table = 'receipts_tr' if lang == 'tur' else 'receipts_eng'
        conn.execute(f'DELETE FROM {table} WHERE id=?', (record_id,))
        conn.commit(); conn.close()
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

#  EXPORT — save raw + json files separately, or download as zip

@app.route('/export_files', methods=['POST'])
def export_files():
    data    = request.get_json() or {}
    records = data.get('records', [])   # [{filename, raw, structured}]
    if not records: return jsonify({'error': 'No records to export'}), 400

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for rec in records:
            base = os.path.splitext(rec.get('filename', 'receipt'))[0]
            raw  = rec.get('raw', '')
            struc = rec.get('structured', {})
            zf.writestr(f"{base}_raw.txt",  raw)
            zf.writestr(f"{base}_data.json", json.dumps(struc, indent=4, ensure_ascii=False))
    buf.seek(0)
    ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    return send_file(buf, as_attachment=True,
                     download_name=f'receipts_export_{ts}.zip',
                     mimetype='application/zip')


@app.route('/export_excel')
def export_excel():
    lang = request.args.get('lang', 'eng')
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

        conn = get_db()
        if lang == 'tur':
            rows    = conn.execute('SELECT * FROM receipts_tr ORDER BY kayit_tarihi DESC').fetchall()
            headers = ['ID','Şirket Adı','VKN','Tarih','Saat','Fiş No','Ürünler','Toplam KDV','Toplam Tutar','Kayıt Tarihi']
        else:
            rows    = conn.execute('SELECT * FROM receipts_eng ORDER BY saved_datetime DESC').fetchall()
            headers = ['ID','Company Name','Date','Items','Subtotal','Tax','Gratuity','Total','Saved At']
        conn.close()

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Turkish Receipts" if lang == 'tur' else "English Receipts"

        hdr_fill   = PatternFill(start_color="1A1A2E", end_color="1A1A2E", fill_type="solid")
        hdr_font   = Font(bold=True, color="E0C97F", size=11)
        med_border = Border(left=Side(style='medium'),right=Side(style='medium'),
                            top=Side(style='medium'),bottom=Side(style='medium'))
        thn_border = Border(left=Side(style='thin'),right=Side(style='thin'),
                            top=Side(style='thin'),bottom=Side(style='thin'))
        alt_fill   = PatternFill(start_color="F5F0E8", end_color="F5F0E8", fill_type="solid")

        for ci, h in enumerate(headers, 1):
            cell = ws.cell(row=1, column=ci, value=h)
            cell.font=hdr_font; cell.fill=hdr_fill
            cell.alignment=Alignment(horizontal='center',vertical='center')
            cell.border=med_border

        for ri, row in enumerate(rows, 2):
            r = dict(row)
            if lang == 'tur':
                try:
                    items_str = '; '.join(
                        f"{i.get('ad','')} %{i.get('kdv_oran','')} {i.get('fiyat','')}"
                        for i in (json.loads(r['urunler']) if r.get('urunler') else []))
                except: items_str = r.get('urunler','')
                vals = [r.get('id'),r.get('sirket_adi'),r.get('vkn'),r.get('tarih'),
                        r.get('saat'),r.get('fis_no'),items_str,
                        r.get('toplam_kdv'),r.get('toplam_tutar'),r.get('kayit_tarihi')]
            else:
                try:
                    items_str = '; '.join(
                        f"{i.get('qty','?')}x {i.get('name','?')} ${i.get('price','?')}"
                        for i in (json.loads(r['items']) if r.get('items') else []))
                except: items_str = r.get('items','')
                vals = [r.get('id'),r.get('company_name'),r.get('date'),items_str,
                        r.get('subtotal'),r.get('tax'),r.get('gratuity'),
                        r.get('total'),r.get('saved_datetime')]

            for ci, val in enumerate(vals, 1):
                cell = ws.cell(row=ri, column=ci, value=val)
                cell.border=thn_border
                cell.alignment=Alignment(horizontal='left',vertical='center')
                if ri % 2 == 0: cell.fill=alt_fill

        col_widths = [6,22,14,14,10,12,50,12,14,22] if lang=='tur' else [6,22,14,50,12,10,12,12,22]
        for i,w in enumerate(col_widths,1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
        ws.row_dimensions[1].height = 22

        buf = io.BytesIO()
        wb.save(buf); buf.seek(0)
        fname = 'receipts_tr.xlsx' if lang=='tur' else 'receipts_eng.xlsx'
        return send_file(buf, as_attachment=True, download_name=fname,
                         mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    except ImportError:
        return jsonify({'error': 'openpyxl not installed'}), 500
    except Exception as e:
        return jsonify({'error': str(e)}), 500


if __name__ == '__main__':
    app.run(debug=True, port=5000)
