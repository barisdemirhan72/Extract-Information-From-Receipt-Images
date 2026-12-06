"""OCR + parsing engine (Tesseract + regex + optional Groq LLM) with per-user DB helpers."""
import pytesseract
import os
import cv2
import re
import json
import numpy as np
from models import get_db

# Docker/Linux: tesseract is on PATH. On Windows set TESSERACT_CMD in env.
_cmd = os.environ.get('TESSERACT_CMD')
if _cmd:
    pytesseract.pytesseract.tesseract_cmd = _cmd
elif os.name == 'nt':
    pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

# ═══════════════════════════════════════════════════════════════════════════════
#  SHARED PREPROCESSING  (identical in both files — verbatim)
# ═══════════════════════════════════════════════════════════════════════════════

def _preprocess(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
    distorted_img = cv2.medianBlur(gray, 3)
    processed_img = cv2.adaptiveThreshold(
        distorted_img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, 10
    )
    kernel = np.ones((1, 1), np.uint8)
    processed_img = cv2.dilate(processed_img, kernel, iterations=1)
    processed_img = cv2.erode(processed_img, kernel, iterations=1)
    return processed_img


# ═══════════════════════════════════════════════════════════════════════════════
#  ENGLISH PIPELINE — REGEX PARSER  (from ocr_eng.py — verbatim)
# ═══════════════════════════════════════════════════════════════════════════════

def parse_receipt_data(ocr_text):
    """
    Regex-based English parser (legacy / fast path).
    - Noise filter on company name (first line with >=3 letters)
    - Optional qty, accepts comma/space as decimal separator
    - Extended exclusion list (visa, emv, mastercard, amex, cash, change...)
    - Tax: skips "Sub w/Tax" lines (sub not in lower_line check)
    - Keeps highest value for total
    """
    data = {
        "company_name": "Unknown",
        "date": None,
        "items": [],
        "subtotal": 0.0,
        "tax": 0.0,
        "gratuity": 0.0,
        "total": 0.0
    }

    lines = [line.strip() for line in ocr_text.split('\n') if line.strip()]

    for line in lines:
        if len(re.sub(r'[^A-Za-z]', '', line)) >= 3:
            data["company_name"] = line
            break

    for line in lines:
        lower_line = line.lower()

        date_match = re.search(r'(\d{2}/\d{2}/\d{2,4})', line)
        if date_match:
            data["date"] = date_match.group(1)

        item_match = re.search(r'^(?:(\d+)\s+)?(.*?)\s+\$?(\d+[., ]\d{2})$', line)
        exclusions = ["total", "due", "tax", "subtota", "balance", "gratuity",
                      "tip", "visa", "emv", "mastercard", "amex", "cash", "change"]
        if item_match and not any(k in lower_line for k in exclusions):
            qty        = item_match.group(1) if item_match.group(1) else "1"
            name       = item_match.group(2).strip()
            price_str  = item_match.group(3).replace(',', '.').replace(' ', '.')
            data["items"].append({"qty": qty, "name": name, "price": float(price_str)})

        price_match = re.search(r'\$?(\d+[., ]\d{2})$', line)
        if price_match:
            value = float(price_match.group(1).replace(',', '.').replace(' ', '.'))
            if any(k in lower_line for k in ["sub-total", "subtota"]):
                data["subtotal"] = value
            elif "tax" in lower_line and "sub" not in lower_line:
                data["tax"] = value
            elif "gratuity" in lower_line or "tip" in lower_line:
                data["gratuity"] = value
            elif any(k in lower_line for k in ["due", "total", "amt", "amount"]):
                if value > data["total"]:
                    data["total"] = value

    return data


def read_image_eng(img_path: str, lang: str = 'eng'):
    """English OCR — non-ASCII path safe (np.fromfile fix for Turkish Windows paths)."""
    try:
        img_array = np.fromfile(img_path, dtype=np.uint8)
        img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
        if img is None:
            return "[ERROR] Could not read image file.", None
        processed_img = _preprocess(img)
        raw_text      = pytesseract.image_to_string(processed_img, lang=lang,
                                                     config=r'--oem 3 --psm 4')
        structured    = parse_receipt_data(raw_text)
        return raw_text, structured
    except Exception as e:
        return f"[ERROR] Processing failed: {str(e)}", None


# ═══════════════════════════════════════════════════════════════════════════════
#  TURKISH PIPELINE — REGEX PARSER  (from ocr_tr.py — verbatim)
# ═══════════════════════════════════════════════════════════════════════════════

def parse_turkish_receipt_data(ocr_text):
    """
    Regex-based Turkish parser (legacy / fast path).
    - Noise-resistant: skips single-char lines, finds company name by >=3 uppercase Turkish letters
    - VKN: strips spaces before 10-digit match
    - Item regex: "TUHAFIYE 10 *185,00" pattern
    - Prices: accepts spaces in decimals ("185 , 00")
    - KDV and Toplam lines handle spaced decimals
    """
    data = {
        "sirket_adi":   "Bilinmiyor",
        "vkn":          None,
        "tarih":        None,
        "saat":         None,
        "fis_no":       None,
        "urunler":      [],
        "toplam_kdv":   0.0,
        "toplam_tutar": 0.0
    }

    lines = [line.strip() for line in ocr_text.split('\n') if len(line.strip()) > 1]

    for line in lines:
        if re.search(r'[A-ZİŞĞÜÇÖ]{3,}', line.upper()):
            data["sirket_adi"] = line
            break

    for i, line in enumerate(lines):
        line_upper = line.upper().replace(' ', '')

        vkn_match = re.search(r'(\d{10})', line_upper)
        if vkn_match and not data["vkn"]:
            data["vkn"] = vkn_match.group(1)

        tarih_match = re.search(r'(\d{2}[./]\d{2}[./]\d{2,4})', line_upper)
        if tarih_match and not data["tarih"]:
            data["tarih"] = tarih_match.group(1)

        saat_match = re.search(r'(\d{2}:\d{2}(?::\d{2})?)', line_upper)
        if saat_match and not data["saat"]:
            data["saat"] = saat_match.group(1)

        fis_match = re.search(r'(?:FIS|FIŞ|NO)[:\s]*(\d{4,})', line_upper)
        if fis_match and not data["fis_no"]:
            data["fis_no"] = fis_match.group(1)

        item_match = re.search(
            r'^([A-ZİŞĞÜÇÖ]+)\s*%?(\d{1,2})\s*[*X]?\s*(\d+[\s,.]+\d{2})',
            line.upper()
        )
        if item_match and not any(k in line_upper for k in ["TOPLAM", "KDV", "BANKA", "KREDI"]):
            clean_price = item_match.group(3).replace(' ', '').replace(',', '.')
            data["urunler"].append({
                "ad":       item_match.group(1).strip(),
                "kdv_oran": item_match.group(2),
                "fiyat":    float(clean_price)
            })

        if "KDV" in line_upper and "TOPLAM" not in line_upper:
            kdv_val_match = re.search(r'(\d+[\s,.]+\d{2})', line_upper)
            if kdv_val_match:
                clean_kdv = kdv_val_match.group(1).replace(' ', '').replace(',', '.')
                data["toplam_kdv"] = float(clean_kdv)

        if "TOPLAM" in line_upper:
            toplam_match = re.search(r'(\d+[\s,.]+\d{2})', line_upper)
            if toplam_match:
                clean_total = toplam_match.group(1).replace(' ', '').replace(',', '.')
                data["toplam_tutar"] = float(clean_total)

    return data


def read_image_tur(img_path: str, lang: str = 'tur'):
    """Turkish OCR — non-ASCII path safe."""
    try:
        img_array = np.fromfile(img_path, dtype=np.uint8)
        img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
        if img is None:
            return "[HATA] Görsel okunamadı.", None
        processed_img = _preprocess(img)
        raw_text      = pytesseract.image_to_string(processed_img, lang=lang,
                                                     config=r'--oem 3 --psm 4')
        structured    = parse_turkish_receipt_data(raw_text)
        return raw_text, structured
    except Exception as e:
        return f"[HATA] İşlem başarısız: {str(e)}", None


# ═══════════════════════════════════════════════════════════════════════════════
#  PUBLIC ROUTER — Tesseract OCR (unchanged)
# ═══════════════════════════════════════════════════════════════════════════════

def read_image(img_path: str, lang: str = 'eng'):
    """Route to correct pipeline: 'eng' -> ocr_eng, 'tur' -> ocr_tr."""
    if lang == 'tur':
        return read_image_tur(img_path, lang='tur')
    return read_image_eng(img_path, lang='eng')



# ═══════════════════════════════════════════════════════════════════════════════
#  GROQ CLOUD LLM HYBRID PARSER  (key from GROQ_API_KEY env var ONLY)
# ═══════════════════════════════════════════════════════════════════════════════
_GROQ_MODEL_ID = os.environ.get('GROQ_MODEL', 'llama-3.3-70b-versatile')
_groq_client = None

_ENG_SCHEMA_EXAMPLE = {
    "company_name": "Unknown", "date": None,
    "items": [{"qty": "1", "name": "ITEM NAME", "price": 0.0}],
    "subtotal": 0.0, "tax": 0.0, "gratuity": 0.0, "total": 0.0
}
_TUR_SCHEMA_EXAMPLE = {
    "sirket_adi": "Bilinmiyor", "vkn": None, "tarih": None, "saat": None, "fis_no": None,
    "urunler": [{"ad": "URUN ADI", "kdv_oran": "10", "fiyat": 0.0}],
    "toplam_kdv": 0.0, "toplam_tutar": 0.0
}


def groq_available() -> bool:
    return bool(os.environ.get('GROQ_API_KEY'))


def _get_groq_client():
    global _groq_client
    if _groq_client is not None:
        return _groq_client
    key = os.environ.get('GROQ_API_KEY')
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set.")
    try:
        from groq import Groq
    except ImportError as e:
        raise RuntimeError(f"'groq' package not installed: {e}")
    _groq_client = Groq(api_key=key, timeout=30.0)
    return _groq_client


def _build_prompt(raw_text: str, lang: str) -> str:
    if lang == 'tur':
        schema = json.dumps(_TUR_SCHEMA_EXAMPLE, ensure_ascii=False, indent=2)
        return (
            "Asagidaki metin Tesseract OCR'dan alinan ham bir Turk fis/fatura ciktisidir. "
            "SADECE asagidaki semaya uygun GECERLI bir JSON nesnesi dondur.\n\n"
            f"JSON semasi:\n{schema}\n\n"
            "Kurallar:\n- fiyat ve toplam alanlari sayi olmali (nokta ondalik).\n"
            "- vkn 10 haneli sayidir, yoksa null.\n- tarih/saat formatini koru.\n"
            "- OCR hatalarini makul sekilde duzelt; bilgi uydurma.\n\n"
            f"OCR METNI:\n---\n{raw_text}\n---"
        )
    schema = json.dumps(_ENG_SCHEMA_EXAMPLE, ensure_ascii=False, indent=2)
    return (
        "The text below is raw Tesseract OCR output of an English receipt. "
        "Return ONLY a single VALID JSON object matching the schema.\n\n"
        f"JSON schema:\n{schema}\n\n"
        "Rules:\n- subtotal, tax, gratuity, total and prices are numbers.\n"
        "- Missing: 0.0 for numbers, null for text, [] for lists.\n"
        "- total is the largest 'total / amount due' value.\n"
        "- Fix obvious OCR artefacts but never invent data.\n\n"
        f"OCR TEXT:\n---\n{raw_text}\n---"
    )


def _extract_json(text: str) -> dict:
    text = re.sub(r'```(?:json)?', '', text).strip()
    start = text.find('{')
    if start == -1:
        raise ValueError("No JSON object found in model output.")
    depth = 0
    for i in range(start, len(text)):
        if text[i] == '{':
            depth += 1
        elif text[i] == '}':
            depth -= 1
            if depth == 0:
                return json.loads(text[start:i + 1])
    raise ValueError("Unbalanced JSON braces in model output.")


def _num(v):
    try:
        return float(str(v).replace(',', '.').replace(' ', ''))
    except (TypeError, ValueError):
        return 0.0


def _normalize(parsed: dict, lang: str) -> dict:
    template = _TUR_SCHEMA_EXAMPLE if lang == 'tur' else _ENG_SCHEMA_EXAMPLE
    out = {}
    for key, default in template.items():
        out[key] = parsed.get(key, [] if isinstance(default, list) else default)
    if lang == 'tur':
        out['toplam_kdv'] = _num(out['toplam_kdv']); out['toplam_tutar'] = _num(out['toplam_tutar'])
        out['urunler'] = [{"ad": str(i.get('ad', '')), "kdv_oran": str(i.get('kdv_oran', '')),
                           "fiyat": _num(i.get('fiyat'))} for i in out['urunler'] if isinstance(i, dict)]
    else:
        for k in ('subtotal', 'tax', 'gratuity', 'total'):
            out[k] = _num(out[k])
        out['items'] = [{"qty": str(i.get('qty', '1')), "name": str(i.get('name', '')),
                         "price": _num(i.get('price'))} for i in out['items'] if isinstance(i, dict)]
    return out


def parse_with_llm(raw_text: str, lang: str = 'eng') -> dict:
    client = _get_groq_client()
    resp = client.chat.completions.create(
        model=_GROQ_MODEL_ID,
        messages=[
            {"role": "system", "content": "You convert OCR receipt text into strict JSON. Output JSON only."},
            {"role": "user", "content": _build_prompt(raw_text[:8000], lang)},
        ],
        temperature=0,
        max_tokens=1024,
        response_format={"type": "json_object"},
    )
    return _normalize(_extract_json(resp.choices[0].message.content), lang)


def read_image_with_llm(img_path: str, lang: str = 'eng'):
    """OCR + Groq parsing. Returns (raw_text, structured, used_llm)."""
    raw_text, regex_structured = read_image(img_path, lang=lang)
    if regex_structured is None:
        return raw_text, None, False
    try:
        return raw_text, parse_with_llm(raw_text, lang), True
    except Exception as e:
        print(f"[WARN] LLM parsing failed, using regex: {type(e).__name__}: {e}")
        return raw_text, regex_structured, False


def reparse_text_with_llm(raw_text: str, lang: str = 'eng'):
    try:
        return parse_with_llm(raw_text, lang), True
    except Exception as e:
        print(f"[WARN] LLM re-parse failed, using regex: {type(e).__name__}: {e}")
        if lang == 'tur':
            return parse_turkish_receipt_data(raw_text), False
        return parse_receipt_data(raw_text), False


# ═══════════════════════════════════════════════════════════════════════════════
#  USER-SCOPED DATABASE ACCESS
# ═══════════════════════════════════════════════════════════════════════════════
def _f(v):
    return _num(v)


def save_to_db(data: dict, user_id: int, lang: str = 'eng', raw_text: str = ''):
    conn = get_db()
    try:
        if lang == 'tur':
            conn.execute('''INSERT INTO receipts_tr
                (user_id, sirket_adi, vkn, tarih, saat, fis_no, urunler, toplam_kdv, toplam_tutar, raw_text)
                VALUES (?,?,?,?,?,?,?,?,?,?)''', (
                user_id, data.get("sirket_adi", "Bilinmiyor"), data.get("vkn"), data.get("tarih"),
                data.get("saat"), data.get("fis_no"),
                json.dumps(data.get("urunler", []), ensure_ascii=False),
                _f(data.get("toplam_kdv")), _f(data.get("toplam_tutar")), raw_text))
        else:
            conn.execute('''INSERT INTO receipts_eng
                (user_id, company_name, date, items, subtotal, tax, gratuity, total, raw_text)
                VALUES (?,?,?,?,?,?,?,?,?)''', (
                user_id, data.get("company_name", "Unknown"), data.get("date"),
                json.dumps(data.get("items", []), ensure_ascii=False),
                _f(data.get("subtotal")), _f(data.get("tax")), _f(data.get("gratuity")),
                _f(data.get("total")), raw_text))
        conn.commit()
    finally:
        conn.close()


def get_records(user_id: int, lang: str = 'eng'):
    table, order, key = (('receipts_tr', 'kayit_tarihi', 'urunler') if lang == 'tur'
                         else ('receipts_eng', 'saved_datetime', 'items'))
    conn = get_db()
    try:
        rows = conn.execute(f'SELECT * FROM {table} WHERE user_id=? ORDER BY {order} DESC', (user_id,)).fetchall()
    finally:
        conn.close()
    out = []
    for row in rows:
        r = dict(row)
        try:
            r[key] = json.loads(r[key]) if r.get(key) else []
        except Exception:
            r[key] = []
        out.append(r)
    return out


def delete_record(record_id, user_id: int, lang: str = 'eng') -> bool:
    table = 'receipts_tr' if lang == 'tur' else 'receipts_eng'
    conn = get_db()
    try:
        cur = conn.execute(f'DELETE FROM {table} WHERE id=? AND user_id=?', (record_id, user_id))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()
