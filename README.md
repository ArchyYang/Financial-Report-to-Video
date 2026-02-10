# 📈 Financial Report to Video

<p align="center">
  <strong>Automatically convert financial reports (10-K, 10-Q, earnings reports) into engaging video explanations using NotebookLM</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11+-blue.svg" alt="Python">
  <img src="https://img.shields.io/badge/NotebookLM-Automation-orange.svg" alt="NotebookLM">
  <img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License">
</p>

---

## ✨ Features

| Feature | Description |
|---------|-------------|
| 📄 **PDF Import** | Import financial reports from local files or URLs |
| 🎬 **Video Generation** | Automatically generate video explanations via NotebookLM |
| 💾 **Status Tracking** | SQLite database tracks processing status |
| 🔐 **Login Persistence** | Google login session saved for future runs |
| 📊 **Organized Storage** | Videos organized by ticker symbol |

---

## 🚀 Quick Start

### 1. Installation

```bash
# Clone or navigate to the project
cd financial-report-to-video

# Create and activate virtual environment (recommended)
python -m venv .venv
source .venv/bin/activate  # On macOS/Linux
# .venv\Scripts\activate   # On Windows

# Install the package
pip install -e .

# Install browser
playwright install chromium
```

### 2. First-time Login

```bash
srv login
```

> Browser opens for Google login. Complete login and the session will be saved.

### 3. Import a Financial Report

Ticker and period are **auto-detected** from the filename when possible:

```bash
# Auto-detection from filename (AAPL_10K_2024.pdf → ticker=AAPL, period=2024-10K)
srv import-pdf --local ~/Downloads/AAPL_10K_2024.pdf

# Manual override if auto-detection fails
srv import-pdf --local ~/Downloads/report.pdf --ticker AAPL --period 2024-10K

# From URL
srv import-pdf --url "https://example.com/TSLA-Q4-2024.pdf"
```

**Supported filename patterns:**
- `AAPL_10K_2024.pdf` → ticker=AAPL, period=2024-10K
- `TSLA-Q4-2024.pdf` → ticker=TSLA, period=2024-Q4
- `MSFT_annual_report_2024.pdf` → ticker=MSFT, period=2024

### 4. Generate Video

```bash
# Phase 1: Upload and trigger video generation
srv upload --ticker AAPL --headful

# Wait a few minutes for video generation...

# Phase 2: Download the generated video
srv download-video --ticker AAPL --headful
```

Or run the full pipeline:

```bash
srv run --ticker AAPL --headful
```

---

## 📖 Commands

| Command | Description |
|---------|-------------|
| `srv login` | Google login for NotebookLM |
| `srv import` | Import PDF (local file or URL) |
| `srv upload` | **Phase 1**: Upload to NotebookLM, trigger video generation |
| `srv download-video` | **Phase 2**: Download generated videos |
| `srv run` | Full pipeline: upload → wait → download |
| `srv status` | Show processing status |
| `srv list` | List all reports |

### Common Options

```bash
--ticker, -t     Stock ticker symbol (e.g., AAPL, TSLA)
--period, -p     Report period (e.g., 2024-Q4, 2024-10K)
--headful        Show browser window (for debugging)
--force, -f      Force reprocessing
--debug          Enable debug logging
```

---

## 📁 Directory Structure

```
financial-report-to-video/
├── srv/                    # Main package
│   ├── cli.py              # CLI commands
│   ├── config.py           # Configuration
│   ├── db.py               # SQLite database
│   ├── nblm_bot.py         # NotebookLM automation
│   ├── pdf_handler.py      # PDF import/download
│   └── utils.py            # Utility functions
├── data/                   # Data directory (auto-created)
│   ├── srv.db              # SQLite database
│   ├── pdfs/               # Imported PDFs (by ticker)
│   ├── videos/             # Generated videos (by ticker)
│   └── profiles/           # Browser profile (login state)
├── pyproject.toml
├── .env.example
└── README.md
```

---

## 📊 Status Tracking

```
NEW → PDF_OK → NBLM_OK → VIDEO_OK
 │                          │
 └──────── ERROR ◄──────────┘
```

| Status | Meaning |
|--------|---------|
| `NEW` | Report created, no PDF yet |
| `PDF_OK` | PDF imported/downloaded |
| `NBLM_OK` | Uploaded to NotebookLM, video generating |
| `VIDEO_OK` | Video downloaded |
| `ERROR` | Processing failed (will retry) |

Check status:

```bash
srv status
srv status --ticker AAPL
srv status --status ERROR
```

---

## 💡 Tips

1. **First run requires `--headful`** to complete Google login
2. **Video generation takes 3-5 minutes** - don't download immediately after upload
3. **Use `--force`** to reprocess reports
4. **Check screenshots** in `data/profiles/screenshots/` if something fails

---

## 🛠️ Tech Stack

- **Python 3.11+** - Core language
- **Playwright** - Browser automation
- **SQLite** - Status persistence
- **Click** - CLI framework
- **Requests** - HTTP downloads

---

## 📄 License

MIT License © 2026
