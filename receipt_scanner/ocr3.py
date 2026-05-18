import pytesseract
import os
import sys
import cv2
import re
import json
import sqlite3

# Add tesseract path if needed (Windows)
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

# Database setup
def init_db():
    """Create database and table if not exists"""
    conn = sqlite3.connect('receipts.db')
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS receipts (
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
    """Save parsed receipt data to the database"""
    conn = sqlite3.connect('receipts.db')
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO receipts (company_name, date, items, subtotal, tax, gratuity, total)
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
    print("[INFO] Receipt data saved to database.")

def parse_receipt_data(ocr_text):
    """
    Extract Data from OCR Text using Regex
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
    
    # Company Name: First meaningful line
    if lines:
        data["company_name"] = lines[0]

    for line in lines:
        lower_line = line.lower()

        # 1. Date (Regex)
        date_match = re.search(r'(\d{2}/\d{2}/\d{2,4})', line)
        if date_match:
            data["date"] = date_match.group(1)

        # 2. Item Details (Quantity + Name + Price)
        # Example: 2 HOUSE VODKA $24.00
        item_match = re.search(r'(\d+)\s+(.*?)\s+\$?(\d+\.\d{2})', line)
        if item_match and not any(keyword in lower_line for keyword in ["total", "due", "tax", "subtotal"]):
            data["items"].append({
                "qty": item_match.group(1),
                "name": item_match.group(2),
                "price": float(item_match.group(3))
            })

        # 3. Monetary Values (Subtotal, Tax, Gratuity, Total)
        price_match = re.search(r'\$?(\d+\.\d{2})', line)
        if price_match:
            value = float(price_match.group(1))
            if any(k in lower_line for k in ["sub-total", "subtotal"]):
                data["subtotal"] = value
            elif "tax" in lower_line:
                data["tax"] = value
            elif "gratuity" in lower_line:
                data["gratuity"] = value
            elif any(k in lower_line for k in ["due", "total", "amt", "ant", "ant due", "amt due", "amount", "amount due", "total due" , "Ant Due"]):
                data["total"] = value

    return data

def read_image(img_path, lang='eng'):
    """
    Extracts text from a single image and parses it to structured data
    """
    try:
        img = cv2.imread(img_path)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        processed_img = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, 10)
        custom_config = r'--oem 3 --psm 4'
        
        # Take text with OCR
        raw_text = pytesseract.image_to_string(processed_img, lang=lang, config=custom_config)
        
        # Parse the raw text to extract structured data
        structured_data = parse_receipt_data(raw_text)
        
        # Return both raw text and structured data
        return raw_text, structured_data
    except:
        return "[ERROR] Unable to process file: {0}".format(img_path), None

def read_images_from_dir(dir_path, lang='eng', write_to_file=False):
    converted_data = {}
    for file_ in os.listdir(dir_path):
        if file_.lower().endswith(('png', 'jpeg', 'jpg')):
            full_path = os.path.join(dir_path, file_)
            raw_text, structured_data = read_image(full_path, lang=lang)
            converted_data[full_path] = {"raw": raw_text, "structured": structured_data}
            
            if write_to_file and structured_data:
                _write_to_file(json.dumps(structured_data, indent=4, ensure_ascii=False), 
                               os.path.splitext(full_path)[0] + "_data.json")
    return converted_data

def _write_to_file(text, file_path):
    print("[INFO] Writing data to file: {0}".format(file_path))
    with open(file_path, 'w', encoding='utf-8') as fp:
        fp.write(text)

if __name__ == '__main__':
    init_db()  # Initialize the database
    if len(sys.argv) == 1:
        print("python3 ocr3.py <path>")
        exit(1)

    target = sys.argv[1]

    if os.path.isdir(target):
        read_images_from_dir(target, write_to_file=True)
    elif os.path.exists(target):
        raw, structured = read_image(target)
        print("\n--- RAW TEXT ---")
        print(raw)
        print("\n--- STRUCTURED DATA (JSON) ---")
        print(json.dumps(structured, indent=4, ensure_ascii=False))
        
        if structured:
            save_to_db(structured)
    else:
        print("Invalid path.")