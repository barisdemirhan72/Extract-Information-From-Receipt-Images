"""
ocr_engine.py  —  Unified OCR Engine (Final)
==============================================
Sources (logic copied verbatim, unchanged):
  ocr_eng.py  →  English pipeline   table: receipts_eng
  ocr_tr.py   →  Turkish pipeline   table: receipts_tr
"""

import pytesseract
import os
import cv2
import re
import json
import sqlite3
import numpy as np

pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'receipts.db')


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
#  ENGLISH PIPELINE  (from ocr_eng.py — verbatim)
# ═══════════════════════════════════════════════════════════════════════════════

def parse_receipt_data(ocr_text):
    """
    From ocr_eng.py (final version):
    - Noise filter on company name (first line with ≥3 letters)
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

    # 1. Company Name — first line with at least 3 letters (noise filter)
    for line in lines:
        if len(re.sub(r'[^A-Za-z]', '', line)) >= 3:
            data["company_name"] = line
            break

    for line in lines:
        lower_line = line.lower()

        # 2. Date
        date_match = re.search(r'(\d{2}/\d{2}/\d{2,4})', line)
        if date_match:
            data["date"] = date_match.group(1)

        # 3. Items — optional qty, price allows dot/comma/space as decimal
        item_match = re.search(r'^(?:(\d+)\s+)?(.*?)\s+\$?(\d+[., ]\d{2})$', line)
        exclusions = ["total", "due", "tax", "subtota", "balance", "gratuity",
                      "tip", "visa", "emv", "mastercard", "amex", "cash", "change"]
        if item_match and not any(k in lower_line for k in exclusions):
            qty        = item_match.group(1) if item_match.group(1) else "1"
            name       = item_match.group(2).strip()
            price_str  = item_match.group(3).replace(',', '.').replace(' ', '.')
            data["items"].append({"qty": qty, "name": name, "price": float(price_str)})

        # 4. Monetary values — price allows dot/comma/space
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
#  TURKISH PIPELINE  (from ocr_tr.py — verbatim)
# ═══════════════════════════════════════════════════════════════════════════════

def parse_turkish_receipt_data(ocr_text):
    """
    From ocr_tr.py (final version):
    - Noise-resistant: skips single-char lines, finds company name by ≥3 uppercase Turkish letters
    - VKN: strips spaces before 10-digit match
    - Item regex: "TUHAFİYE 10 *185,00" pattern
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

    # Filter out blank lines and single-character noise
    lines = [line.strip() for line in ocr_text.split('\n') if len(line.strip()) > 1]

    # 1. Company name — first line with ≥3 uppercase Turkish letters
    for line in lines:
        if re.search(r'[A-ZİŞĞÜÇÖ]{3,}', line.upper()):
            data["sirket_adi"] = line
            break

    for i, line in enumerate(lines):
        line_upper = line.upper().replace(' ', '')  # strip spaces for pattern matching

        # 2. VKN
        vkn_match = re.search(r'(\d{10})', line_upper)
        if vkn_match and not data["vkn"]:
            data["vkn"] = vkn_match.group(1)

        # 3. Date and time
        tarih_match = re.search(r'(\d{2}[./]\d{2}[./]\d{2,4})', line_upper)
        if tarih_match and not data["tarih"]:
            data["tarih"] = tarih_match.group(1)

        saat_match = re.search(r'(\d{2}:\d{2}(?::\d{2})?)', line_upper)
        if saat_match and not data["saat"]:
            data["saat"] = saat_match.group(1)

        # 4. Receipt number
        fis_match = re.search(r'(?:FIS|FIŞ|NO)[:\s]*(\d{4,})', line_upper)
        if fis_match and not data["fis_no"]:
            data["fis_no"] = fis_match.group(1)

        # 5. Items: Name + optional % + KDV rate + price (spaces in decimals allowed)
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

        # 6. Total KDV
        if "KDV" in line_upper and "TOPLAM" not in line_upper:
            kdv_val_match = re.search(r'(\d+[\s,.]+\d{2})', line_upper)
            if kdv_val_match:
                clean_kdv = kdv_val_match.group(1).replace(' ', '').replace(',', '.')
                data["toplam_kdv"] = float(clean_kdv)

        # 7. Total amount (handles spaced decimals like "185 , 00")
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
#  PUBLIC ROUTER
# ═══════════════════════════════════════════════════════════════════════════════

def read_image(img_path: str, lang: str = 'eng'):
    """Route to correct pipeline: 'eng' → ocr_eng, 'tur' → ocr_tr."""
    if lang == 'tur':
        return read_image_tur(img_path, lang='tur')
    return read_image_eng(img_path, lang='eng')


# ═══════════════════════════════════════════════════════════════════════════════
#  DATABASE
# ═══════════════════════════════════════════════════════════════════════════════

def init_db():
    """Create receipts_eng and receipts_tr tables if they don't exist."""
    conn   = sqlite3.connect(_DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS receipts_eng (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name   TEXT,
            date           TEXT,
            items          TEXT,
            subtotal       REAL,
            tax            REAL,
            gratuity       REAL,
            total          REAL,
            saved_datetime TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS receipts_tr (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            sirket_adi     TEXT,
            vkn            TEXT,
            tarih          TEXT,
            saat           TEXT,
            fis_no         TEXT,
            urunler        TEXT,
            toplam_kdv     REAL,
            toplam_tutar   REAL,
            raw_text       TEXT,
            kayit_tarihi   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()


def save_to_db(data: dict, lang: str = 'eng', raw_text: str = ''):
    """Save to receipts_eng or receipts_tr based on language."""
    conn   = sqlite3.connect(_DB_PATH)
    cursor = conn.cursor()
    if lang == 'tur':
        cursor.execute('''
            INSERT INTO receipts_tr
                (sirket_adi, vkn, tarih, saat, fis_no, urunler, toplam_kdv, toplam_tutar, raw_text)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            data.get("sirket_adi",   "Bilinmiyor"),
            data.get("vkn"),
            data.get("tarih"),
            data.get("saat"),
            data.get("fis_no"),
            json.dumps(data.get("urunler", []), ensure_ascii=False),
            data.get("toplam_kdv",   0.0),
            data.get("toplam_tutar", 0.0),
            raw_text
        ))
        print("[BİLGİ] Fiş veritabanına kaydedildi.")
    else:
        cursor.execute('''
            INSERT INTO receipts_eng
                (company_name, date, items, subtotal, tax, gratuity, total)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (
            data.get("company_name", "Unknown"),
            data.get("date"),
            json.dumps(data.get("items", []), ensure_ascii=False),
            data.get("subtotal", 0.0),
            data.get("tax",      0.0),
            data.get("gratuity", 0.0),
            data.get("total",    0.0)
        ))
        print("[INFO] Receipt saved to database.")
    conn.commit()
    conn.close()
