import pytesseract
import os
import sys
import cv2
import re
import json
import sqlite3
import numpy as np

# Configure Tesseract executable path for Windows environments
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

def init_db():
    conn = sqlite3.connect('receipts.db')
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS receipts_eng (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name TEXT,
            date TEXT,
            items TEXT,
            subtotal REAL,
            tax REAL,
            gratuity REAL,
            total REAL,
            saved_datetime TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()

def save_to_db(data):
    """
    Inserts structured receipt data into the SQLite database.[cite: 6]
    """
    conn = sqlite3.connect('receipts.db')
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO receipts_eng (company_name, date, items, subtotal, tax, gratuity, total)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (
        data["company_name"],
        data["date"],
        json.dumps(data["items"], ensure_ascii=False),
        data["subtotal"],
        data["tax"],
        data["gratuity"],
        data["total"]
    ))
    conn.commit()
    conn.close()
    print("[INFO] Receipt data successfully saved to database.")

def preprocess_for_receipts(img):
    # 1. Conversion to Grayscale
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    
    # 2. Rescaling to increase character size for better recognition
    gray = cv2.resize(gray, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)

    # 3. Noise Removal using Median Blur
    distorted_img = cv2.medianBlur(gray, 3)

    # 4. Adaptive Binarization to handle varying lighting conditions
    processed_img = cv2.adaptiveThreshold(
        distorted_img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, 10
    )

    # 5. Dilation and Erosion to normalize character thickness
    kernel = np.ones((1, 1), np.uint8)
    processed_img = cv2.dilate(processed_img, kernel, iterations=1)
    processed_img = cv2.erode(processed_img, kernel, iterations=1)

    return processed_img

def parse_receipt_data(ocr_text):
    """
    Analyzes raw OCR text to extract structured fields using flexible Regular Expressions.
    Optimized for receipts without explicit quantities, common OCR typos, and noise.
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
    
    # 1. Company Name Extraction (Gürültü Filtresi)
    # Sadece anlamlı harfler içeren (en az 3 harf) ilk satırı şirket adı olarak al
    for line in lines:
        if len(re.sub(r'[^A-Za-z]', '', line)) >= 3:
            data["company_name"] = line
            break

    for line in lines:
        lower_line = line.lower()

        # 2. Date Extraction (Matches MM/DD/YY or MM/DD/YYYY)
        date_match = re.search(r'(\d{2}/\d{2}/\d{2,4})', line)
        if date_match:
            data["date"] = date_match.group(1)

        # 3. Item Details Extraction
        # \d+[., ]\d{2} -> Fiyatlarda nokta, virgül veya "BOŞLUK" (OCR hatası) kabul et
        item_match = re.search(r'^(?:(\d+)\s+)?(.*?)\s+\$?(\d+[., ]\d{2})$', line)
        
        # Ürün Listesine Girmeyecek Kelimeler (Genişletildi)
        exclusions = ["total", "due", "tax", "subtota", "balance", "gratuity", "tip", "visa", "emv", "mastercard", "amex", "cash", "change"]
        
        if item_match and not any(k in lower_line for k in exclusions):
            qty = item_match.group(1) if item_match.group(1) else "1"
            name = item_match.group(2).strip()
            # Fiyatı noktaya çevirirken aradaki boşlukları (24 00) da düzelt
            price_str = item_match.group(3).replace(',', '.').replace(' ', '.')
            price = float(price_str)
            
            data["items"].append({
                "qty": qty,
                "name": name,
                "price": price
            })

        # 4. Monetary Values
        # Yine satır sonundaki fiyatlarda boşluklara (OCR hatalarına) izin ver
        price_match = re.search(r'\$?(\d+[., ]\d{2})$', line)
        if price_match:
            value = float(price_match.group(1).replace(',', '.').replace(' ', '.'))
            
            if any(k in lower_line for k in ["sub-total", "subtota"]):
                data["subtotal"] = value
            # Sadece içinde "tax" geçenleri al, ama "sub" (Sub w/Tax) geçenleri alma!
            elif "tax" in lower_line and "sub" not in lower_line:
                data["tax"] = value
            elif "gratuity" in lower_line or "tip" in lower_line:
                data["gratuity"] = value
            elif any(k in lower_line for k in ["due", "total", "amt", "amount"]):
                if value > data["total"]:
                    data["total"] = value

    return data

def read_image(img_path, lang='eng'):
    """
    Reads an image, applies preprocessing, and performs OCR.
    Returns both raw text and parsed structured data.[cite: 6]
    """
    try:
        img = cv2.imread(img_path)
        if img is None:
            return "[ERROR] Could not read image file.", None

        processed_img = preprocess_for_receipts(img)

        custom_config = r'--oem 3 --psm 4'
        raw_text = pytesseract.image_to_string(processed_img, lang=lang, config=custom_config)
        
        structured_data = parse_receipt_data(raw_text)
        
        return raw_text, structured_data
    except Exception as e:
        return f"[ERROR] Processing failed: {str(e)}", None

if __name__ == '__main__':
    init_db()
    
    if len(sys.argv) < 2:
        print("Usage: python ocr_eng.py <image_path>")
        sys.exit(1)

    target_path = sys.argv[1]

    if os.path.exists(target_path):
        raw, structured = read_image(target_path)
        
        print("\n=== RAW EXTRACTED TEXT ===")
        print(raw)
        
        print("\n=== STRUCTURED JSON DATA ===")
        print(json.dumps(structured, indent=4, ensure_ascii=False))
        
        if structured:
            save_to_db(structured)
    else:
        print("[ERROR] Provided path does not exist.")