import pytesseract
import os
import sys
import cv2
import re
import json
import sqlite3
import numpy as np

# Define Tesseract executable path for Windows environments
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

def init_db():
    conn = sqlite3.connect('receipts.db')
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS receipts_tr (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sirket_adi TEXT,
            vkn TEXT,
            tarih TEXT,
            saat TEXT,
            fis_no TEXT,
            urunler TEXT,
            toplam_kdv REAL,
            toplam_tutar REAL,
            raw_text TEXT,
            kayit_tarihi TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()

def save_to_db(data, raw_text):
    conn = sqlite3.connect('receipts.db')
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO receipts_tr (sirket_adi, vkn, tarih, saat, fis_no, urunler, toplam_kdv, toplam_tutar, raw_text)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        data["sirket_adi"],
        data["vkn"],
        data["tarih"],
        data["saat"],
        data["fis_no"],
        json.dumps(data["urunler"], ensure_ascii=False),
        data["toplam_kdv"],
        data["toplam_tutar"],
        raw_text
    ))
    conn.commit()
    conn.close()
    print("[BİLGİ] Fiş verileri başarıyla veritabanına kaydedildi.")

def preprocess_for_receipts(img):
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

def parse_turkish_receipt_data(ocr_text):
    """
    Türkçe fişler için optimize edilmiş, gürültüye dayanıklı Regex ayrıştırıcı.
    """
    data = {
        "sirket_adi": "Bilinmiyor",
        "vkn": None,
        "tarih": None,
        "saat": None,
        "fis_no": None,
        "urunler": [],
        "toplam_kdv": 0.0,
        "toplam_tutar": 0.0
    }

    # Boş satırları ve anlamsız tekil karakterleri temizle
    lines = [line.strip() for line in ocr_text.split('\n') if len(line.strip()) > 1]
    
    # 1. Şirket Adı: En az 3 harf içeren ilk satırı bul (">" gibi gürültüleri eler)
    for line in lines:
        if re.search(r'[A-ZİŞĞÜÇÖ]{3,}', line.upper()):
            data["sirket_adi"] = line
            break

    for i, line in enumerate(lines):
        line_upper = line.upper().replace(' ', '') # Boşlukları temizleyerek kontrol et

        # 2. VKN (Vergi Kimlik Numarası)
        vkn_match = re.search(r'(\d{10})', line_upper)
        if vkn_match and not data["vkn"]:
            data["vkn"] = vkn_match.group(1)

        # 3. Tarih ve Saat
        tarih_match = re.search(r'(\d{2}[./]\d{2}[./]\d{2,4})', line_upper)
        if tarih_match and not data["tarih"]:
            data["tarih"] = tarih_match.group(1)

        saat_match = re.search(r'(\d{2}:\d{2}(?::\d{2})?)', line_upper)
        if saat_match and not data["saat"]:
            data["saat"] = saat_match.group(1)

        # 4. Fiş No
        fis_match = re.search(r'(?:FIS|FIŞ|NO)[:\s]*(\d{4,})', line_upper)
        if fis_match and not data["fis_no"]:
            data["fis_no"] = fis_match.group(1)

        # 5. Ürün Yakalama: Ürün Adı + (Opsiyonel %) + KDV Oranı + Fiyat
        # Örn: "TUHAFİYE 10 *185,00" satırını yakalar
        item_match = re.search(r'^([A-ZİŞĞÜÇÖ]+)\s*%?(\d{1,2})\s*[*X]?\s*(\d+[\s,.]+\d{2})', line.upper())
        if item_match and not any(k in line_upper for k in ["TOPLAM", "KDV", "BANKA", "KREDI"]):
            clean_price = item_match.group(3).replace(' ', '').replace(',', '.')
            data["urunler"].append({
                "ad": item_match.group(1).strip(),
                "kdv_oran": item_match.group(2),
                "fiyat": float(clean_price)
            })

        # 6. Toplam KDV (KDV satırı bağımsızsa)
        if "KDV" in line_upper and "TOPLAM" not in line_upper:
            kdv_val_match = re.search(r'(\d+[\s,.]+\d{2})', line_upper)
            if kdv_val_match:
                clean_kdv = kdv_val_match.group(1).replace(' ', '').replace(',', '.')
                data["toplam_kdv"] = float(clean_kdv)

        # 7. Toplam Tutar (Boşluk içeren virgülleri yakalar: "185 , 00")
        if "TOPLAM" in line_upper:
            toplam_match = re.search(r'(\d+[\s,.]+\d{2})', line_upper)
            if toplam_match:
                clean_total = toplam_match.group(1).replace(' ', '').replace(',', '.')
                data["toplam_tutar"] = float(clean_total)

    return data

def process_image(img_path, lang='tur'):
    """
    Görseli okur, OCR işlemini yapar ve yapılandırılmış veriyi döndürür.[cite: 9]
    """
    try:
        img = cv2.imread(img_path)
        if img is None:
            return "[HATA] Görsel okunamadı.", None

        processed_img = preprocess_for_receipts(img)

        custom_config = r'--oem 3 --psm 4'
        raw_text = pytesseract.image_to_string(processed_img, lang=lang, config=custom_config)
        
        structured_data = parse_turkish_receipt_data(raw_text)
        
        return raw_text, structured_data
    except Exception as e:
        return f"[HATA] İşlem başarısız: {str(e)}", None

if __name__ == '__main__':
    init_db()  
    
    if len(sys.argv) < 2:
        print("Kullanım: python muhasebe_ocr.py <gorsel_yolu>")
        sys.exit(1)

    target_path = sys.argv[1]

    if os.path.exists(target_path):
        raw, structured = process_image(target_path)
        
        print("\n=== RAW (HAM) OCR METNİ ===")
        print(raw)
        
        print("\n=== JSON ÇIKTISI (MUHASEBE VERİLERİ) ===")
        print(json.dumps(structured, indent=4, ensure_ascii=False))
        
        if structured:
            save_to_db(structured, raw)
    else:
        print("[HATA] Belirtilen dosya yolu bulunamadı.")