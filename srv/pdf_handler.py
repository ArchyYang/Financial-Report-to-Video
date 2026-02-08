"""
PDF handler module for Stock Report Video.

Handles importing PDFs from local files or downloading from URLs.
"""

import shutil
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import requests

from .config import (
    DOWNLOAD_CHUNK_SIZE,
    PDF_DIR,
    REQUEST_TIMEOUT,
    Status,
    USER_AGENT,
)
from .db import get_report, update_status, upsert_report
from .utils import ensure_dir, generate_report_id, get_logger, sha256_file

logger = get_logger()


def get_pdf_dir(ticker: str) -> Path:
    """
    Get the PDF directory for a ticker.
    
    Args:
        ticker: Stock ticker symbol
        
    Returns:
        Path to ticker's PDF directory
    """
    return ensure_dir(PDF_DIR / ticker.upper())


def import_local_pdf(
    pdf_path: Path,
    ticker: str,
    period: str,
    company_name: Optional[str] = None,
    force: bool = False
) -> Optional[Path]:
    """
    Import a PDF from the local filesystem.
    
    Copies the PDF to the data directory and creates a database record.
    
    Args:
        pdf_path: Path to the source PDF file
        ticker: Stock ticker symbol
        period: Report period (e.g., "2024-Q4", "2024-10K")
        company_name: Optional company name
        force: Force re-import even if file exists
        
    Returns:
        Path to the imported PDF, or None on failure
    """
    report_id = generate_report_id(ticker, period)
    
    # Validate source file
    if not pdf_path.exists():
        logger.error(f"Source PDF not found: {pdf_path}")
        return None
    
    if not pdf_path.suffix.lower() == ".pdf":
        logger.error(f"File is not a PDF: {pdf_path}")
        return None
    
    # Check existing record
    report = get_report(report_id)
    
    # Determine destination path
    dest_dir = get_pdf_dir(ticker)
    dest_path = dest_dir / f"{report_id}.pdf"
    
    # Check for existing file
    if dest_path.exists() and not force:
        existing_sha = sha256_file(dest_path)
        source_sha = sha256_file(pdf_path)
        
        if existing_sha == source_sha:
            logger.info(f"PDF already exists with matching hash: {report_id}")
            return dest_path
        
        logger.warning(f"PDF hash mismatch for {report_id}, re-importing")
    
    # Copy the file
    try:
        shutil.copy2(pdf_path, dest_path)
        pdf_sha256 = sha256_file(dest_path)
        
        # Update database
        upsert_report(
            report_id=report_id,
            ticker=ticker.upper(),
            period=period.upper(),
            company_name=company_name,
            pdf_path=str(dest_path),
            pdf_sha256=pdf_sha256,
            status=Status.PDF_OK,
        )
        
        logger.info(f"Imported PDF: {dest_path} ({dest_path.stat().st_size / 1024:.1f} KB)")
        return dest_path
        
    except Exception as e:
        error_msg = f"Failed to import PDF for {report_id}: {e}"
        logger.error(error_msg)
        
        if report:
            update_status(report_id, Status.ERROR, error=error_msg, increment_retry=True)
        
        return None


def download_pdf_from_url(
    url: str,
    ticker: str,
    period: str,
    company_name: Optional[str] = None,
    force: bool = False
) -> Optional[Path]:
    """
    Download a PDF from a URL.
    
    Args:
        url: URL to download the PDF from
        ticker: Stock ticker symbol
        period: Report period
        company_name: Optional company name
        force: Force re-download even if file exists
        
    Returns:
        Path to the downloaded PDF, or None on failure
    """
    report_id = generate_report_id(ticker, period)
    
    # Check existing record
    report = get_report(report_id)
    
    # Determine destination path
    dest_dir = get_pdf_dir(ticker)
    dest_path = dest_dir / f"{report_id}.pdf"
    
    # Check for existing file
    if dest_path.exists() and not force:
        if report and report.pdf_sha256:
            existing_sha = sha256_file(dest_path)
            if existing_sha == report.pdf_sha256:
                logger.info(f"PDF already exists with matching hash: {report_id}")
                return dest_path
        
        logger.warning(f"Re-downloading PDF for {report_id}")
    
    logger.info(f"Downloading PDF from: {url}")
    
    headers = {"User-Agent": USER_AGENT}
    
    try:
        response = requests.get(
            url,
            headers=headers,
            timeout=REQUEST_TIMEOUT,
            stream=True
        )
        response.raise_for_status()
        
        # Check content type
        content_type = response.headers.get("Content-Type", "")
        if "pdf" not in content_type.lower() and "octet-stream" not in content_type.lower():
            logger.warning(f"Unexpected content type for {report_id}: {content_type}")
        
        # Download in chunks
        with open(dest_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=DOWNLOAD_CHUNK_SIZE):
                if chunk:
                    f.write(chunk)
        
        # Compute hash
        pdf_sha256 = sha256_file(dest_path)
        
        # Update database
        upsert_report(
            report_id=report_id,
            ticker=ticker.upper(),
            period=period.upper(),
            company_name=company_name,
            pdf_url=url,
            pdf_path=str(dest_path),
            pdf_sha256=pdf_sha256,
            status=Status.PDF_OK,
        )
        
        logger.info(f"Downloaded PDF: {dest_path} ({dest_path.stat().st_size / 1024:.1f} KB)")
        return dest_path
        
    except requests.RequestException as e:
        error_msg = f"Failed to download PDF for {report_id}: {e}"
        logger.error(error_msg)
        
        if report:
            update_status(report_id, Status.ERROR, error=error_msg, increment_retry=True)
        
        return None


def import_pdf(
    source: str,
    ticker: str,
    period: str,
    company_name: Optional[str] = None,
    force: bool = False
) -> Optional[Path]:
    """
    Import a PDF from either a local path or URL.
    
    Automatically detects whether source is a local file or URL.
    
    Args:
        source: Local file path or URL
        ticker: Stock ticker symbol
        period: Report period
        company_name: Optional company name
        force: Force re-import
        
    Returns:
        Path to the imported PDF, or None on failure
    """
    # Check if it's a URL
    parsed = urlparse(source)
    if parsed.scheme in ("http", "https"):
        return download_pdf_from_url(url=source, ticker=ticker, period=period, 
                                     company_name=company_name, force=force)
    else:
        # Treat as local path
        local_path = Path(source).expanduser().resolve()
        return import_local_pdf(pdf_path=local_path, ticker=ticker, period=period,
                                company_name=company_name, force=force)
