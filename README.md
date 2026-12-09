# 🧾 Extract Information From Receipt Images

A multi-user Flask web application that scans receipt images with **Tesseract OCR**, extracts structured data from **English and Turkish** receipts, lets you review and edit the results, and stores them in SQLite. Parsing can be done with rule-based regex parsers or, optionally, with an AI model through the **Groq cloud API**. The whole app ships as a hardened Docker setup behind an Nginx HTTPS proxy.

📄 **Published research:** the first version of this project is described in a peer-reviewed article, [*Developing a Web Platform to Extract Information from Receipt Images*](https://doi.org/10.71350/jner.2026166) (Journal of Natural and Engineering Research, 2026).

![Python](https://img.shields.io/badge/Python-3.12-blue?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.x-black?logo=flask&logoColor=white)
![Tesseract](https://img.shields.io/badge/Tesseract-OCR-5C9EE6)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-DB-003B57?logo=sqlite&logoColor=white)
[![DOI](https://img.shields.io/badge/DOI-10.71350%2Fjner.2026166-blue)](https://doi.org/10.71350/jner.2026166)
![License](https://img.shields.io/badge/License-MIT-lightgrey)

---

## 📌 Contents

- [About the Project](#-about-the-project)
- [Research Paper](#-research-paper)
- [Features](#-features)
- [Screenshots](#-screenshots)
- [How It Works](#-how-it-works)
- [Tech Stack](#-tech-stack)
- [Install Tesseract](#-install-tesseract)
- [Quick Start](#-quick-start)
- [Configuration](#-configuration)
- [Database](#-database)
- [Citation](#-citation)
- [License](#-license)

---

## 📖 About the Project

Receipts are unstructured: every store prints a different layout, and OCR output is noisy. This project turns a receipt photo into clean, structured, editable data (company, date, items, tax, total) and keeps it in a per-user database that can be exported to Excel or ZIP.

Each user has their own account, uploads and records. The first account that registers becomes the **admin**, who can manage users and monitor activity from an admin panel.

## 📄 Research Paper

The first version of this project was published as a journal article:

> **Developing a Web Platform to Extract Information from Receipt Images**
> Barış Demirhan, Yakup Kutlu — Iskenderun Technical University, Department of Computer Engineering
> *Journal of Natural and Engineering Research*, 2026, 2(1): 56–71 (CC BY 4.0)
> 🔗 DOI: [10.71350/jner.2026166](https://doi.org/10.71350/jner.2026166) · [ResearchGate](https://www.researchgate.net/publication/413797759_Developing_a_Web_Platform_to_Extract_Information_from_Receipt_Images)

**What the paper covers**

- The OpenCV **image preprocessing pipeline** and why each step is used for thermal receipt photos
- The **English and Turkish regex parsers** and the OCR-noise handling inside them
- The **hybrid AI parser** (local OCR + cloud LLM, with regex fallback)
- The **review-before-save** interface, database design and export options
- Observed limitations and future work (layout-aware models such as LayoutLMv3, a custom Turkish/English receipt dataset, PDF input)

**What has changed since the paper**

The paper describes the original single-user, local version. This repository goes further:

| | Paper (first version) | This repository |
|---|---|---|
| Users | Single-user, local | Multi-user accounts with login and an admin panel |
| Deployment | Local Windows setup | Docker Compose + Nginx (HTTPS) |
| AI model | Openai gpt-oss-120b via Groq | Model set through `GROQ_MODEL` in `.env` |
| Security | – | CSRF protection, rate limiting, secure cookies, upload validation |

The OCR preprocessing and the regex parsers follow the paper's method.

## ✨ Features

- **OCR for English and Turkish receipts** with an OpenCV preprocessing pipeline
- **Two parsing modes:** fast rule-based **regex** parsers, or **AI parsing** via Groq
- **Automatic fallback:** if the AI mode is unavailable (no API key, package missing, API error), the regex parser runs instead and the UI shows a badge
- **Two-way editing:** edit the raw OCR text, then re-parse with regex or AI without rescanning the image
- **Review before save:** extracted data is shown as editable fields before it is written to the database
- **Batch scanning** of multiple receipts at once
- **Per-user accounts** with registration, login, logout and password hashing
- **Admin panel:** dashboard statistics, user management (ban / promote / delete), activity log and receipt overview
- **Export** saved receipts to **Excel** (`.xlsx`) or **ZIP** (raw text + JSON per receipt)
- **Security:** CSRF protection, rate limiting, secure session cookies, upload validation (PNG/JPEG signature check, 16 MB limit), non-root read-only Docker container

## 🖼 Screenshots

**Scanner:** upload receipts, choose the language and scan them one by one or in batches, with regex or AI parsing.

![Scanner](docs/scanner.png)

**Receipt preview:** the selected receipt is shown next to its raw OCR text and the extracted fields, so results can be checked against the original.

![Receipt preview](docs/preview.png)

**Batch review:** every scanned receipt is shown as editable fields (here a Turkish receipt) before it is saved or exported.

![Batch review](docs/batch-review.png)

**Admin panel:** dashboard statistics, top users and a live activity log.

![Admin panel](docs/admin-panel.png)

## 🔄 How It Works

```
Receipt image (PNG / JPEG)
        │
        ▼
 Preprocessing (OpenCV)  ──►  Tesseract OCR  ──►  raw text
                                                     │
                       ┌─────────────────────────────┤
                       ▼                             ▼
              Regex parser (default)        AI parser (Groq, optional)
              EN / TR rule-based            raw text → same JSON schema
                       │                             │
                       └──────────────┬──────────────┘
                                      ▼
                    Review & edit in the UI  ──►  SQLite  ──►  Excel / ZIP
```

### 1️⃣ Image Preprocessing

Photos of thermal receipts suffer from low contrast, uneven lighting and noise, so every image goes through the same pipeline before OCR:

| Step | Operation | Why |
|------|-----------|-----|
| 1 | Grayscale conversion | Removes colour information that is irrelevant for text |
| 2 | Bicubic upscaling (×1.5) | Brings low-resolution phone photos to a character size Tesseract reads well |
| 3 | Median blur (kernel 3) | Removes salt-and-pepper noise while keeping edges sharp |
| 4 | Adaptive Gaussian thresholding (block size 21, C = 10) | Handles shadows and uneven illumination |
| 5 | Dilation + erosion (1×1 kernel) | Light normalisation step, can be tuned for broken characters |

### 2️⃣ OCR

The preprocessed image is read with Tesseract (`eng` and `tur` language data) using `--oem 3 --psm 4`, a mode that suits receipts: a single column of text with variable character sizes.

### 3️⃣ Parsing

| Mode | How it works |
|------|--------------|
| **Regex** (default) | Separate rule-based parsers for English and Turkish receipts |
| **AI (Groq)** | The raw OCR text (not the image) is sent to a Groq-hosted model with a prompt that contains the target JSON schema; the JSON response is extracted even if the model adds stray text or code fences |

Both modes produce the **same JSON schema**, so the UI, database and exports work identically for either one.

**Extracted fields**

| English receipt | Turkish receipt |
|-----------------|-----------------|
| `company_name`, `date` | `sirket_adi`, `vkn`, `tarih`, `saat`, `fis_no` |
| `items` (qty, name, price) | `urunler` (ad, kdv_oran, fiyat) |
| `subtotal`, `tax`, `gratuity`, `total` | `toplam_kdv`, `toplam_tutar` |

### 4️⃣ Review, Save and Export

The structured fields can be edited in the UI before being saved to the database. Saved receipts can be exported per language to an Excel file, or selected receipts can be downloaded as a ZIP.

## 🛠 Tech Stack

| Area | Tools |
|------|-------|
| Backend | Flask, Flask-Login, Flask-WTF (CSRF), Flask-Limiter, Gunicorn |
| OCR / Image | Tesseract (via `pytesseract`), OpenCV, NumPy |
| AI parsing | Groq API |
| Storage / Export | SQLite, openpyxl |
| Deployment | Docker, Docker Compose, Nginx |

## 🔧 Install Tesseract

Tesseract is the OCR engine of this project: without it, nothing can be scanned.

> 🐳 **Using Docker?** You can skip this section. The Docker image already contains Tesseract with English and Turkish language data.

Install it with a single command:

**Windows** (PowerShell or CMD)

```bash
winget install --id UB-Mannheim.TesseractOCR -e
```

**macOS**

```bash
brew install tesseract tesseract-lang
```

**Ubuntu / Debian**

```bash
sudo apt install -y tesseract-ocr tesseract-ocr-eng tesseract-ocr-tur
```

**Turkish language data on Windows:** the Windows installer only includes English by default. To scan Turkish receipts, download `tur.traineddata` into Tesseract's `tessdata` folder (run PowerShell as administrator):

```powershell
Invoke-WebRequest -Uri "https://github.com/tesseract-ocr/tessdata/raw/main/tur.traineddata" -OutFile "C:\Program Files\Tesseract-OCR\tessdata\tur.traineddata"
```

Check the installation (you should see `eng` and `tur` in the list):

```bash
tesseract --list-langs
```

On Windows the app looks for Tesseract at `C:\Program Files\Tesseract-OCR\tesseract.exe`. If you installed it somewhere else, set the `TESSERACT_CMD` environment variable to the full path of `tesseract.exe`.

## 🚀 Quick Start

### Option A: Docker (recommended)

You only need **Docker** and **Git**. Python and Tesseract do not have to be installed.

```bash
git clone https://github.com/barisdemirhan72/Extract-Information-From-Receipt-Images.git
cd Extract-Information-From-Receipt-Images

cp .env.example .env            # Windows: copy .env.example .env
# edit .env and set your own SECRET_KEY (and optionally GROQ_API_KEY)

# put fullchain.pem and privkey.pem in nginx/certs/ (or generate a self-signed one):
mkdir -p nginx/certs
openssl req -x509 -nodes -newkey rsa:2048 -days 365 \
  -keyout nginx/certs/privkey.pem -out nginx/certs/fullchain.pem -subj "/CN=localhost"

docker compose up -d --build
```

Then open **https://localhost**, sign up, and the **first account becomes the admin**. (A self-signed certificate will show a browser warning; this is expected for local use.)

Every deployment uses its own `.env`, its own keys and its own database stored in a Docker volume, so no secrets are shared.

### Option B: Run without Docker

Requires **Python 3.12** and [Tesseract](#-install-tesseract).

```bash
git clone https://github.com/barisdemirhan72/Extract-Information-From-Receipt-Images.git
cd Extract-Information-From-Receipt-Images

pip install -r requirements.txt python-dotenv

cp .env.example .env            # Windows: copy .env.example .env
# edit .env and set your own SECRET_KEY

python app.py
```

Then open **http://127.0.0.1:5000**.

## ⚙️ Configuration

Settings are read from the `.env` file (see `.env.example`).

| Variable | Required | Description |
|----------|----------|-------------|
| `SECRET_KEY` | ✅ Yes | Signs Flask sessions. Generate one with `python -c "import secrets; print(secrets.token_hex(32))"` |
| `GROQ_API_KEY` | No | Enables AI parsing. Get a key at [console.groq.com/keys](https://console.groq.com/keys). If empty, only regex parsing is used |
| `GROQ_MODEL` | No | Groq model used for parsing (default in `.env.example`: `openai/gpt-oss-120b`) |
| `TESSERACT_CMD` | No | Full path to the Tesseract executable, only needed if it is not in the default location |

> 🔒 **Security notes:** never commit `.env`. If a key was ever pasted into a chat, file or repository, revoke it and create a new one. The first registered user becomes the admin, so register your own account first after deploying.

## 🗄 Database

SQLite database with four tables:

| Table | Content |
|-------|---------|
| `users` | email, display name, password hash, role (`user` / `admin`), ban status, last login |
| `receipts_eng` | English receipts: company, date, items (JSON), subtotal, tax, gratuity, total, raw text |
| `receipts_tr` | Turkish receipts: `sirket_adi`, `vkn`, `tarih`, `saat`, `fis_no`, `urunler` (JSON), `toplam_kdv`, `toplam_tutar`, raw text |
| `activity_log` | logins, scans, deletions and other actions (shown in the admin panel) |

Receipts are linked to their owner, so users only see their own records.

## 📚 Citation

If you use this project in your work, please cite the article:

```bibtex
@article{demirhan2026receipt,
  author  = {Demirhan, Barış and Kutlu, Yakup},
  title   = {Developing a Web Platform to Extract Information from Receipt Images},
  journal = {Journal of Natural and Engineering Research},
  year    = {2026},
  volume  = {2},
  number  = {1},
  pages   = {56--71},
  doi     = {10.71350/jner.2026166}
}
```

## 📄 License

This project is licensed under the [MIT License](LICENSE). The research article is distributed under CC BY 4.0.

## 👤 Author

**Barış Demirhan**

---

> ⚠️ OCR and AI parsing can make mistakes, so always review the extracted values before relying on them.
