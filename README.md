# Receipt Scanner and Store

A locally-hosted Flask web application for scanning receipt images with
Tesseract OCR, extracting structured data (English and Turkish), reviewing
and editing the results, and storing them in SQLite. Includes an optional
AI-powered parsing mode using the **Groq cloud API**.

---

## AI Parsing: Groq Cloud (not local Qwen)

Earlier versions of this project used a locally-hosted Qwen2-VL-2B-Instruct
model, which required a ~4-5GB download, a GPU, and `torch`/`transformers`.

This version replaces that with a lightweight **cloud API call to Groq**:

- **Tesseract OCR is completely unchanged.** Image preprocessing, the
  `_preprocess()` pipeline, `read_image()`, and both regex parsers
  (`parse_receipt_data` for English, `parse_turkish_receipt_data` for
  Turkish) are untouched and remain the default.
- The raw OCR text (not the image) is sent to a Groq-hosted model
  (`llama-3.3-70b-versatile`) with a prompt asking it to return the *same
  JSON schema* the regex parsers produce. Because the schema is identical,
  nothing downstream (database, UI fields, exports) needed to change.
- **Automatic fallback** -- if `groq` isn't installed, or `GROQ_API_KEY`
  isn't set, or the API call fails for any reason, every AI route falls
  back to the regex parser and reports this via the
  `⚠ AI unavailable → regex fallback` badge in the UI.

The two-way editing workflow is unchanged: edit the *Raw OCR Text* box,
then click **"Re-parse with AI"** or **"Re-parse (Regex)"** to refresh the
structured fields without rescanning the image.

---

## Setup

### 1. Core requirements

    pip install flask pytesseract opencv-python numpy openpyxl

### 2. AI parsing (Groq)

    pip install groq

### 3. Get a Groq API key

1. Go to https://console.groq.com/keys
2. Create a free API key.
3. **Never paste your key into code, chat, or commit it to git.**

### 4. Set the GROQ_API_KEY environment variable

Pick the option for your OS / workflow:

**Windows (Command Prompt) -- current session only:**

    set GROQ_API_KEY=your_key_here

**Windows (PowerShell) -- current session only:**

    $env:GROQ_API_KEY="your_key_here"

**Windows -- persist across sessions:**

    setx GROQ_API_KEY "your_key_here"

(then open a new terminal for it to take effect)

**macOS / Linux -- current session only:**

    export GROQ_API_KEY=your_key_here

**macOS / Linux -- persist (add to ~/.bashrc or ~/.zshrc):**

    echo 'export GROQ_API_KEY=your_key_here' >> ~/.bashrc

**Using a .env file (recommended for projects):**

    pip install python-dotenv

Create a file named `.env` in the project root (and add `.env` to
`.gitignore` so it's never committed):

    GROQ_API_KEY=your_key_here

Then at the very top of `app.py`, add:

    from dotenv import load_dotenv
    load_dotenv()

### 5. Tesseract OCR (unchanged)

- Windows: install from
  https://github.com/UB-Mannheim/tesseract/wiki, default path
  `C:\Program Files\Tesseract-OCR\tesseract.exe` is already configured.
- For Turkish receipts, also place `tur.traineddata` in
  `C:\Program Files\Tesseract-OCR\tessdata\`.

---

## Running

    python app.py

Then open http://localhost:5000

---

## If you previously used a Groq key in plaintext

If you ever pasted a real API key into a chat, file, script, or committed
it to a repository, treat it as compromised:

1. Go to https://console.groq.com/keys
2. Revoke / delete the old key.
3. Generate a new key.
4. Set the new key as an environment variable as described above --
   never paste it directly into source files.

---

## Project Structure

    receipt_scanner/
    |
    |-- app.py               Flask web server and all API routes (UNCHANGED)
    |-- ocr_engine.py         OCR + regex parsers (unchanged) + Groq hybrid parser
    |-- requirements.txt     Python dependencies (core + optional groq)
    |-- receipts.db          SQLite database (created automatically)
    |
    |-- uploads/             Uploaded receipt images
    |-- exports/             Exported ZIP files
    |
    |-- templates/
        |-- index.html       Main user interface (AI controls)

---

## New UI Elements (unchanged from previous version)

### Left panel

- **🔍 Scan (Regex)** -- existing behaviour, unchanged.
- **✨ Scan (AI)** -- runs Tesseract OCR (unchanged), then parses the
  resulting raw text via the Groq API.
- **⚡ Scan All Selected** -- batch regex scan (unchanged).

### Right panel

- **✨ AI Parser Settings** -- opens a modal explaining the regex vs AI
  trade-off and the one-time setup needed for AI parsing.
- **↻ Re-parse Current with AI** -- shortcut to re-parse the currently
  shown raw text with the AI model.
- **✨ Scan Selected (AI)** -- batch AI scan for all checked receipts.

### Middle panel -- Raw OCR Text label

- **✨ Re-parse with AI** -- sends whatever is currently in the Raw OCR
  Text box (including your manual edits) to the Groq API and refreshes the
  structured fields below. Updated fields briefly highlight in purple.
- **↺ Re-parse (Regex)** -- same idea, but uses the fast regex parser.

### Parser badge

- **⚡ Regex parser** -- the default rule-based parser.
- **✨ AI parser (Groq)** -- the cloud model ran successfully.
- **⚠ AI unavailable -> regex fallback** -- `groq` package missing,
  `GROQ_API_KEY` not set, or the API call failed, so regex ran instead.

---

## API Routes (unchanged)

| Route | Method | Description |
|---|---|---|
| `/scan_llm` | POST | Single-receipt OCR (unchanged) + Groq AI parsing. |
| `/scan_batch_llm` | POST | Batch version of `/scan_llm`. |
| `/reparse_llm` | POST | Re-parse raw text (no OCR) with the Groq API. |
| `/reparse_regex` | POST | Re-parse raw text (no OCR) with the regex parser. |

All existing routes (`/scan`, `/scan_batch`, `/save_to_db`, `/save_batch`,
`/db_records`, `/export_excel`, `/export_files`, etc.) are unchanged.
`app.py` required **no code changes at all** -- only `ocr_engine.py` was
modified, since `parse_with_llm`, `read_image_with_llm`, and
`reparse_text_with_llm` keep the exact same function signatures.

---

## How the Groq Parser Works (ocr_engine.py)

```python
# Tesseract OCR step -- UNCHANGED
raw_text, regex_structured = read_image(path, lang="eng")

# NEW: ask Groq's llama-3.3-70b-versatile to convert raw_text into the SAME
# JSON schema as parse_receipt_data() / parse_turkish_receipt_data()
llm_structured = parse_with_llm(raw_text, lang="eng")
```

The prompt sent to the model explicitly includes the target JSON schema
(field names, types, and an example), so the model's output can be
inserted directly into the existing database save / UI population code
without any schema translation step.

`_extract_json()` robustly pulls the JSON object out of the model's
response even if it adds stray text or markdown code fences around it.
If the model output can't be parsed as JSON, or the client/key aren't
available, the function raises and the caller falls back to the regex
parser for that language.

---

## Database Schema

Unchanged:

- `receipts_eng` -- company_name, date, items (JSON), subtotal, tax,
  gratuity, total, saved_datetime.
- `receipts_tr` -- sirket_adi, vkn, tarih, saat, fis_no, urunler (JSON),
  toplam_kdv, toplam_tutar, raw_text, kayit_tarihi.

Both the regex parser and the AI parser produce dictionaries with exactly
these keys, so records saved via either path are indistinguishable in the
database.
