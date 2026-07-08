
import pytesseract
import os
import cv2
import re
import json
import sqlite3
import numpy as np

pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'receipts.db')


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


def parse_receipt_data(ocr_text):
   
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


def parse_turkish_receipt_data(ocr_text):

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


def read_image(img_path: str, lang: str = 'eng'):
    """Route to correct pipeline: 'eng' -> ocr_eng, 'tur' -> ocr_tr."""
    if lang == 'tur':
        return read_image_tur(img_path, lang='tur')
    return read_image_eng(img_path, lang='eng')

_GROQ_MODEL_ID = "llama-3.3-70b-versatile"
_groq_client = None

_ENG_SCHEMA_EXAMPLE = {
    "company_name": "Unknown",
    "date": None,
    "items": [{"qty": "1", "name": "ITEM NAME", "price": 0.0}],
    "subtotal": 0.0,
    "tax": 0.0,
    "gratuity": 0.0,
    "total": 0.0
}

_TUR_SCHEMA_EXAMPLE = {
    "sirket_adi": "Bilinmiyor",
    "vkn": None,
    "tarih": None,
    "saat": None,
    "fis_no": None,
    "urunler": [{"ad": "URUN ADI", "kdv_oran": "10", "fiyat": 0.0}],
    "toplam_kdv": 0.0,
    "toplam_tutar": 0.0
}


def _build_prompt(raw_text: str, lang: str) -> str:
    """Builds the instruction prompt sent to the Groq-hosted model."""
    if lang == 'tur':
        schema = json.dumps(_TUR_SCHEMA_EXAMPLE, ensure_ascii=False, indent=2)
        return (
            "Asagidaki metin, bir Tesseract OCR motorundan alinan ham bir Turk "
            "fis/fatura ciktisidir. Bu metni analiz et ve SADECE asagidaki JSON "
            "semasina UYGUN, GECERLI bir JSON nesnesi dondur. Aciklama, yorum "
            "veya markdown kod bloklari EKLEME -- sadece JSON.\n\n"
            f"JSON semasi (alan adlari ve tipleri AYNEN korunmali):\n{schema}\n\n"
            "Kurallar:\n"
            "- fiyat ve toplam alanlari sayi (float) olmali, virgul yerine nokta kullan.\n"
            "- vkn 10 haneli bir sayidir, varsa yaz, yoksa null birak.\n"
            "- tarih ve saat formatlarini OCR ciktisindaki gibi koru.\n"
            "- urunler listesinde her urun icin ad, kdv_oran ve fiyat alanlarini doldur.\n"
            "- OCR hatalarini (yanlis bosluk, kacik karakter vb.) makul sekilde duzelt.\n\n"
            f"OCR METNI:\n---\n{raw_text}\n---\n\nJSON:"
        )
    else:
        schema = json.dumps(_ENG_SCHEMA_EXAMPLE, ensure_ascii=False, indent=2)
        return (
            "The following text is raw output from a Tesseract OCR engine "
            "scanning an English-language receipt. Analyze it and return "
            "ONLY a single, VALID JSON object that matches the schema below. "
            "Do NOT include explanations, comments, or markdown code fences -- "
            "JSON only.\n\n"
            f"JSON schema (field names and types must match exactly):\n{schema}\n\n"
            "Rules:\n"
            "- subtotal, tax, gratuity, total, and item prices must be numbers (floats).\n"
            "- If a field cannot be found, use the default shown in the schema "
            "(0.0 for numbers, null for missing text fields, [] for empty lists).\n"
            "- For the 'total', prefer the largest 'total/amount due' style value.\n"
            "- Fix obvious OCR artefacts (stray spaces in numbers, OCR'd commas "
            "that should be decimal points, etc.) where reasonable.\n\n"
            f"OCR TEXT:\n---\n{raw_text}\n---\n\nJSON:"
        )


def _get_groq_client():
    global _groq_client

    if _groq_client is not None:
        return _groq_client

    try:
        from groq import Groq
    except ImportError as e:
        raise RuntimeError(
            "The 'groq' package is not installed. Run: pip install groq\n"
            f"Original error: {e}"
        )

    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY environment variable is not set. Get a free key at "
            "https://console.groq.com/keys and set it, e.g.:\n"
            "  Windows (cmd):        set GROQ_API_KEY=your_key_here\n"
            "  Windows (PowerShell): $env:GROQ_API_KEY=\"your_key_here\"\n"
            "  macOS/Linux:          export GROQ_API_KEY=your_key_here\n"
            "Never hardcode the key directly in source files."
        )

    try:
        _groq_client = Groq(api_key=api_key)
        return _groq_client
    except Exception as e:
        raise RuntimeError(f"Failed to create Groq client: {e}")


def _extract_json(text: str) -> dict:
    # Strip markdown code fences if present
    text = re.sub(r'```(?:json)?', '', text).strip()

    # Find the first { ... } block via brace counting (handles nested objects)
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
                candidate = text[start:i + 1]
                return json.loads(candidate)

    raise ValueError("Unbalanced JSON braces in model output.")


def parse_with_llm(raw_text: str, lang: str = 'eng', max_new_tokens: int = 512) -> dict:
    client = _get_groq_client()
    prompt = _build_prompt(raw_text, lang)

    try:
        completion = client.chat.completions.create(
            model=_GROQ_MODEL_ID,
            messages=[
                {"role": "system", "content": "You are a precise data-extraction "
                                               "assistant that responds with JSON only."},
                {"role": "user", "content": prompt},
            ],
            temperature=0,
            max_tokens=max_new_tokens,
        )
    except Exception as e:
        raise RuntimeError(f"Groq API request failed: {e}")

    output_text = completion.choices[0].message.content or ""
    parsed = _extract_json(output_text)

    # Defensive normalization: make sure all expected keys exist, falling
    # back to schema defaults for anything the model omitted.
    template = _TUR_SCHEMA_EXAMPLE if lang == 'tur' else _ENG_SCHEMA_EXAMPLE
    for key, default in template.items():
        if key not in parsed:
            parsed[key] = [] if isinstance(default, list) else default

    return parsed


def read_image_with_llm(img_path: str, lang: str = 'eng'):
   
    raw_text, _regex_structured = read_image(img_path, lang=lang)

    if _regex_structured is None:
        # OCR itself failed -- nothing for the LLM to work with either.
        return raw_text, None, False

    try:
        llm_structured = parse_with_llm(raw_text, lang=lang)
        return raw_text, llm_structured, True
    except (RuntimeError, ValueError, Exception) as e:
        print(f"[WARN] LLM parsing failed, falling back to regex: {e}")
        return raw_text, _regex_structured, False


def reparse_text_with_llm(raw_text: str, lang: str = 'eng'):
    
    try:
        return parse_with_llm(raw_text, lang=lang), True
    except (RuntimeError, ValueError, Exception) as e:
        print(f"[WARN] LLM re-parse failed, falling back to regex: {e}")
        if lang == 'tur':
            return parse_turkish_receipt_data(raw_text), False
        return parse_receipt_data(raw_text), False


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
