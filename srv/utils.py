"""
Utility functions for Stock Report Video.

Provides logging, file operations, and helper functions.
"""

import hashlib
import logging
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

# =============================================================================
# Logging
# =============================================================================

_logger: Optional[logging.Logger] = None


def get_logger() -> logging.Logger:
    """Get the application logger."""
    global _logger
    if _logger is None:
        _logger = logging.getLogger("srv")
    return _logger


def setup_logging(debug: bool = False) -> None:
    """
    Configure logging for the application.
    
    Args:
        debug: Enable debug level logging
    """
    level = logging.DEBUG if debug else logging.INFO
    
    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(level)
    
    formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    handler.setFormatter(formatter)
    
    logger = get_logger()
    logger.setLevel(level)
    logger.addHandler(handler)


# =============================================================================
# File Operations
# =============================================================================

def sha256_file(file_path: Path) -> str:
    """
    Calculate SHA256 hash of a file.
    
    Args:
        file_path: Path to file
        
    Returns:
        Hex digest of file hash
    """
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256.update(chunk)
    return sha256.hexdigest()


def ensure_dir(path: Path) -> Path:
    """
    Ensure a directory exists.
    
    Args:
        path: Directory path
        
    Returns:
        The same path
    """
    path.mkdir(parents=True, exist_ok=True)
    return path


def sanitize_filename(name: str, max_length: int = 100) -> str:
    """
    Sanitize a string for use as a filename.
    
    Args:
        name: Original name
        max_length: Maximum length for filename
        
    Returns:
        Sanitized filename
    """
    # Replace problematic characters
    sanitized = re.sub(r'[<>:"/\\|?*]', '_', name)
    # Replace multiple spaces/underscores with single underscore
    sanitized = re.sub(r'[\s_]+', '_', sanitized)
    # Remove leading/trailing underscores
    sanitized = sanitized.strip('_')
    # Truncate if too long
    if len(sanitized) > max_length:
        sanitized = sanitized[:max_length].rstrip('_')
    return sanitized


# =============================================================================
# Report ID Generation
# =============================================================================

def generate_report_id(ticker: str, period: str) -> str:
    """
    Generate a unique report ID from ticker and period.
    
    Args:
        ticker: Stock ticker symbol (e.g., "AAPL")
        period: Report period (e.g., "2024-Q4", "2024-10K")
        
    Returns:
        Report ID in format "{ticker}_{period}"
    """
    ticker_clean = ticker.upper().strip()
    period_clean = period.upper().strip().replace(" ", "-")
    return f"{ticker_clean}_{period_clean}"


# =============================================================================
# Date/Time Helpers
# =============================================================================

def now_iso() -> str:
    """Get current time in ISO format."""
    return datetime.now().isoformat()


# =============================================================================
# Ticker/Period Extraction
# =============================================================================

# Common ticker patterns in financial report filenames
# Examples: AAPL_10K_2024.pdf, TSLA-Q4-2024.pdf, msft_annual_report_2024.pdf
TICKER_PATTERNS = [
    # Pattern: TICKER_PERIOD or TICKER-PERIOD at start
    r'^([A-Za-z]{1,5})[-_](.+?)\.pdf$',
    # Pattern: TICKER followed by report type
    r'^([A-Za-z]{1,5})[-_]?(10-?[KQ]|annual|quarterly|q[1-4]|earnings)',
    # Pattern: Just TICKER at start followed by anything
    r'^([A-Za-z]{2,5})[-_\s]',
]

PERIOD_PATTERNS = [
    # 10-K, 10K, 10-Q, 10Q
    r'(10-?[KQ])',
    # Q1, Q2, Q3, Q4 with year
    r'([Qq][1-4][-_]?\d{4})',
    r'(\d{4}[-_]?[Qq][1-4])',
    # Year with quarter
    r'(\d{4}[-_]?(?:annual|quarterly|q[1-4]))',
    # Just year (for annual reports)
    r'[-_](\d{4})[-_\.]',
]


def extract_ticker_from_filename(filename: str) -> Optional[str]:
    """
    Try to extract stock ticker symbol from a filename.
    
    Supports patterns like:
    - AAPL_10K_2024.pdf
    - TSLA-Q4-2024-earnings.pdf
    - MSFT_annual_report_2024.pdf
    
    Args:
        filename: The filename (with or without path)
        
    Returns:
        Extracted ticker symbol (uppercase), or None if not found
    """
    # Get just the filename without path
    name = Path(filename).stem.upper()
    
    for pattern in TICKER_PATTERNS:
        match = re.search(pattern, filename, re.IGNORECASE)
        if match:
            ticker = match.group(1).upper()
            # Validate: tickers are typically 1-5 uppercase letters
            if 1 <= len(ticker) <= 5 and ticker.isalpha():
                return ticker
    
    # Fallback: check if first part before separator is a valid ticker
    parts = re.split(r'[-_\s]', Path(filename).stem)
    if parts:
        first_part = parts[0].upper()
        if 1 <= len(first_part) <= 5 and first_part.isalpha():
            return first_part
    
    return None


def extract_period_from_filename(filename: str) -> Optional[str]:
    """
    Try to extract report period from a filename.
    
    Supports patterns like:
    - AAPL_10K_2024.pdf -> "2024-10K"
    - TSLA-Q4-2024.pdf -> "2024-Q4"
    - MSFT_2024_Q3.pdf -> "2024-Q3"
    
    Args:
        filename: The filename (with or without path)
        
    Returns:
        Extracted period string, or None if not found
    """
    name = Path(filename).stem
    
    # Try to find period patterns
    for pattern in PERIOD_PATTERNS:
        match = re.search(pattern, name, re.IGNORECASE)
        if match:
            period = match.group(1).upper()
            # Normalize the period format
            period = period.replace('_', '-').replace(' ', '-')
            
            # Try to find year if not in period
            if not re.search(r'\d{4}', period):
                year_match = re.search(r'(\d{4})', name)
                if year_match:
                    period = f"{year_match.group(1)}-{period}"
            
            return period
    
    # Fallback: just try to find a year
    year_match = re.search(r'(\d{4})', name)
    if year_match:
        return year_match.group(1)
    
    return None


def extract_info_from_filename(filename: str) -> tuple[Optional[str], Optional[str]]:
    """
    Extract both ticker and period from a filename.
    
    Args:
        filename: The filename (with or without path)
        
    Returns:
        Tuple of (ticker, period), either may be None
    """
    ticker = extract_ticker_from_filename(filename)
    period = extract_period_from_filename(filename)
    return ticker, period
