import pytesseract
import os
import sys
import cv2
import numpy as np

# Specify the Tesseract path
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

def preprocess_for_receipts(img):
    """
    Preprocessing steps customized for receipts
    """
    # 1. Convert to Grayscale
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    
    # 2. Rescaling
    # Tesseract performs best when characters are approximately 30px in height.
    gray = cv2.resize(gray, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)

    # 3. Noise Removal
    # Median blur removes salt-and-pepper noise
    distorted_img = cv2.medianBlur(gray, 3)

    # 4. Binarization (Thresholding)
    # Adaptive Threshold balances shadows and lighting differences on the receipt
    processed_img = cv2.adaptiveThreshold(
        distorted_img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, 10
    )

    # 5. Dilation and Erosion
    # Used to slightly thicken characters and prevent fragmentation
    kernel = np.ones((1, 1), np.uint8)
    processed_img = cv2.dilate(processed_img, kernel, iterations=1)
    processed_img = cv2.erode(processed_img, kernel, iterations=1)

    return processed_img

def read_image(img_path, lang='tur'):
    """
    Performs OCR on a single image
    """
    try:
        img = cv2.imread(img_path)
        if img is None:
            return "[ERROR] File not found or could not be read."

        # Calling the preprocessing function
        processed_img = preprocess_for_receipts(img)

        # Tesseract Settings: 
        # --oem 3: Default (LTSM + Legacy)
        # --psm 4: Suitable for receipts (Better handling of text in columns)
        custom_config = r'--oem 3 --psm 4'
        
        text = pytesseract.image_to_string(processed_img, lang=lang, config=custom_config)
        return text
    except Exception as e:
        return "[ERROR] An error occurred during processing: {0}".format(str(e))

def read_images_from_dir(dir_path, lang='tur', write_to_file=False):
    """
    Performs OCR on all images within a directory
    """
    converted_text = {}
    if not os.path.exists(dir_path):
        print(f"[ERROR] Directory not found: {dir_path}")
        return converted_text

    for file_ in os.listdir(dir_path):
        if file_.lower().endswith(('png', 'jpeg', 'jpg')):
            full_path = os.path.join(dir_path, file_)
            print(f"[INFO] Processing: {file_}")
            text = read_image(full_path, lang=lang)
            converted_text[full_path] = text
            
            if write_to_file:
                _write_to_file(text, os.path.splitext(full_path)[0] + ".txt")
                
    return converted_text

def _write_to_file(text, file_path):
    print("[INFO] Writing to file: {0}".format(file_path))
    with open(file_path, 'w', encoding='utf-8') as fp:
        fp.write(text)

if __name__ == '__main__':
    if len(sys.argv) == 1:
        print("Usage: python ocr4.py <file_or_directory_path>")
        exit(1)

    path = sys.argv[1]
    if os.path.isdir(path):
        read_images_from_dir(path, write_to_file=True)
    elif os.path.exists(path):
        print(read_image(path))
    else:
        print("Invalid path. Please check again.")