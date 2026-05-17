# Receipt Scanner Using TesseractOCR

A web-based application that extracts structured data from receipt images using Optical Character Recognition (OCR) and stores the results in a local SQLite database. The application supports both English and Turkish receipts through separate processing pipelines.

---

## Project Structure

    receipt_scanner/
    |
    |-- app.py               Flask web server and all API routes
    |-- ocr_engine.py        Unified OCR engine (routes to English or Turkish pipeline)
    |-- ocr_eng.py           English receipt OCR pipeline (source file, unchanged)
    |-- ocr_tr.py            Turkish receipt OCR pipeline (source file, unchanged)
    |-- requirements.txt     Python dependencies
    |-- receipts.db          SQLite database (created automatically on first run)
    |
    |-- uploads/             Uploaded receipt images are stored here
    |-- exports/             Exported ZIP files are stored here
    |
    |-- templates/
        |-- index.html       Main user interface


---

## Requirements

### Software

- Python 3.8 or higher
- Tesseract OCR engine

### Tesseract Installation (Windows)

Download and install Tesseract from the following link:
https://github.com/UB-Mannheim/tesseract/wiki

The default installation path is:
C:\Program Files\Tesseract-OCR\tesseract.exe

This path is already configured in ocr_eng.py, ocr_tr.py, and ocr_engine.py. If you install Tesseract to a different location, update the following line in all three files:

    pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

### Turkish Language Support

If you intend to use the Turkish OCR pipeline, you must also install the Turkish language data file for Tesseract. Download tur.traineddata from the official Tesseract repository:
https://github.com/tesseract-ocr/tessdata

Place the file in the following directory:
C:\Program Files\Tesseract-OCR\tessdata\tur.traineddata

### Python Dependencies

Install all required Python packages by running:

    pip install flask pytesseract opencv-python numpy openpyxl

---

## How to Run

1. Extract the project folder to your desired location.
2. Open a terminal or command prompt inside the receipt_scanner folder.
3. Run the following command:

        python app.py

4. Open your web browser and go to:

        http://localhost:5000

---

## Features

### Language Selection

The application supports two OCR modes selectable from the Change Language button:

- English mode uses the ocr_eng.py pipeline and saves records to the receipts_eng table.
- Turkish mode uses the ocr_tr.py pipeline and saves records to the receipts_tr table.

Switching languages also changes the JSON editor fields to match the schema of the selected language.

### Uploading Receipts

Receipt images can be uploaded by dragging and dropping files onto the upload area, or by clicking the Upload button. Supported formats are PNG, JPG, and JPEG. Multiple files can be uploaded at once.

### Single Receipt Scan

Select a receipt from the left panel to preview it. Click Scan Receipt to run OCR on the selected image. The extracted raw text appears in the upper half of the editor panel, and the structured fields appear in the lower half. You can edit any field before saving.

### Batch Scan

Check the checkbox on one or more receipts in the left panel, then click Scan All Selected. All selected receipts are processed in a single request. After the scan completes, use the Prev and Next buttons to navigate through the results one by one. Each receipt in the list is marked with a color indicator: green for success, red for failure.

### Editing Before Saving

All extracted fields are fully editable before saving. This is intentional because OCR output can contain errors, especially on low-quality or handwritten receipts. Review and correct the data in the JSON editor fields, then save.

### Saving to the Database

Click Save to DB to save the currently displayed receipt to the database. To save multiple receipts at once, click Review All and Save after a batch scan to open the batch review modal. Each receipt in the modal can be edited individually before saving all of them together.

### Exporting Files

Click Save Files to download a ZIP archive containing two files per receipt:
- filename_raw.txt contains the raw OCR text output
- filename_data.json contains the structured extracted data

This export is available for both single receipts and batch results.

### Database Viewer

Click View Database to open the database modal. It contains two tabs, one for English receipts and one for Turkish receipts. Records can be deleted individually. The table uses bold column headers and alternating row colors for readability.

### Export to Excel

Click Export to Excel to download the current database table as a formatted .xlsx file. The exported file includes bold styled headers, alternating row shading, and appropriate column widths. English and Turkish tables are exported separately based on which tab is active in the database modal.

---

## Database Schema

### English Receipts Table (receipts_eng)

    id               Auto-incremented primary key
    company_name     Name of the business
    date             Receipt date in MM/DD/YYYY format
    items            JSON array of line items (qty, name, price)
    subtotal         Subtotal amount
    tax              Tax amount
    gratuity         Tip or gratuity amount
    total            Total amount due
    saved_datetime   Timestamp of when the record was inserted

### Turkish Receipts Table (receipts_tr)

    id               Auto-incremented primary key
    sirket_adi       Company name
    vkn              Tax identification number (10 digits)
    tarih            Receipt date
    saat             Receipt time
    fis_no           Receipt number
    urunler          JSON array of products (ad, kdv_oran, fiyat)
    toplam_kdv       Total VAT amount
    toplam_tutar     Total amount
    raw_text         Full raw OCR text stored for reference
    kayit_tarihi     Timestamp of when the record was inserted

---

## OCR Pipeline Details

### English Pipeline (ocr_eng.py)

The preprocessing steps applied before OCR are as follows:

1. Convert the image to grayscale.
2. Upscale the image by a factor of 1.5 using cubic interpolation to increase character size for better recognition.
3. Apply median blur to remove salt-and-pepper noise.
4. Apply adaptive Gaussian thresholding to handle uneven lighting conditions across the receipt.
5. Apply dilation followed by erosion using a 1x1 kernel to normalize character thickness.

The parser uses regular expressions to extract fields. It handles optional item quantities (defaults to 1 if not present), accepts both period and comma as decimal separators, and handles spaces in decimal values caused by OCR errors. The company name is extracted from the first line that contains at least three alphabetic characters, filtering out noise lines. The tax field specifically excludes lines containing the word "sub" to avoid incorrectly parsing "Sub w/Tax" subtotal lines.

### Turkish Pipeline (ocr_tr.py)

The preprocessing steps are identical to the English pipeline. The parser is designed around common Turkish receipt formats and handles the following:

- Company name is identified as the first line containing at least three uppercase Turkish characters.
- VKN (tax number) is matched as a 10-digit sequence.
- Date formats include both dot and slash separators (DD.MM.YYYY or DD/MM/YYYY).
- Items are matched using the pattern: product name followed by a VAT rate and price.
- Prices handle spaces within decimal values such as "185 , 00".
- Single-character noise lines are filtered out before any parsing begins.

---

## Known Limitations

- OCR accuracy depends heavily on the quality of the receipt image. Blurry, crumpled, or low-contrast receipts may produce incomplete or incorrect results. Always review and edit the extracted data before saving.
- The Turkish pipeline requires the tur.traineddata language file to be installed separately.
- Paths containing non-ASCII characters such as Turkish letters in Windows usernames are handled by reading image files as byte arrays rather than using the standard file path, which avoids a known limitation in OpenCV on Windows.
- The application is intended for local use and does not include authentication or multi-user support.

---

## Notes for Development

The file ocr_engine.py acts as the single entry point for all OCR operations. It imports the preprocessing and parsing logic from ocr_eng.py and ocr_tr.py verbatim and adds a routing layer that selects the correct pipeline based on the language parameter. The original source files (ocr_eng.py and ocr_tr.py) are not modified by the application and can be run independently from the command line for testing purposes.

To run ocr_eng.py directly:

    python ocr_eng.py path\to\receipt.jpg

To run ocr_tr.py directly:

    python ocr_tr.py path\to\fis.jpg
