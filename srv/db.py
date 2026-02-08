"""
Database module for Stock Report Video.

Provides SQLite-based report tracking with status management.
"""

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

from .config import DB_PATH, Status
from .utils import get_logger, now_iso

logger = get_logger()


# =============================================================================
# Data Classes
# =============================================================================

@dataclass
class Report:
    """Represents a financial report record in the database."""
    report_id: str
    ticker: str
    period: str
    company_name: Optional[str] = None
    pdf_url: Optional[str] = None
    pdf_path: Optional[str] = None
    pdf_sha256: Optional[str] = None
    notebooklm_note_name: Optional[str] = None
    video_path: Optional[str] = None
    video_title: Optional[str] = None
    summary: Optional[str] = None
    status: str = Status.NEW
    retry_count: int = 0
    last_error: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


# =============================================================================
# Database Management
# =============================================================================

@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """
    Context manager for database connections.
    
    Yields:
        SQLite connection with row factory enabled
    """
    # Ensure data directory exists
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Initialize the database schema."""
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reports (
                report_id TEXT PRIMARY KEY,
                ticker TEXT NOT NULL,
                period TEXT NOT NULL,
                company_name TEXT,
                pdf_url TEXT,
                pdf_path TEXT,
                pdf_sha256 TEXT,
                notebooklm_note_name TEXT,
                video_path TEXT,
                video_title TEXT,
                summary TEXT,
                status TEXT DEFAULT 'NEW',
                retry_count INTEGER DEFAULT 0,
                last_error TEXT,
                created_at TEXT,
                updated_at TEXT
            )
        """)
        
        # Create indexes for common queries
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ticker ON reports(ticker)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_status ON reports(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_period ON reports(period)")
        
        logger.debug("Database initialized")


# =============================================================================
# CRUD Operations
# =============================================================================

def get_report(report_id: str) -> Optional[Report]:
    """
    Get a report by its ID.
    
    Args:
        report_id: The report ID (ticker_period format)
        
    Returns:
        Report object or None if not found
    """
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM reports WHERE report_id = ?",
            (report_id,)
        ).fetchone()
        
        if row:
            return Report(**dict(row))
        return None


def upsert_report(
    report_id: str,
    ticker: str,
    period: str,
    company_name: Optional[str] = None,
    pdf_url: Optional[str] = None,
    pdf_path: Optional[str] = None,
    pdf_sha256: Optional[str] = None,
    notebooklm_note_name: Optional[str] = None,
    video_path: Optional[str] = None,
    video_title: Optional[str] = None,
    summary: Optional[str] = None,
    status: Optional[str] = None,
    last_error: Optional[str] = None,
) -> Report:
    """
    Insert or update a report record.
    
    Only updates fields that are explicitly provided (not None).
    
    Args:
        report_id: The report ID
        ticker: Stock ticker symbol
        period: Report period
        **kwargs: Optional fields to update
        
    Returns:
        The updated Report object
    """
    now = now_iso()
    
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT * FROM reports WHERE report_id = ?",
            (report_id,)
        ).fetchone()
        
        if existing:
            # Update only provided fields
            updates = []
            params = []
            
            field_map = {
                "company_name": company_name,
                "pdf_url": pdf_url,
                "pdf_path": pdf_path,
                "pdf_sha256": pdf_sha256,
                "notebooklm_note_name": notebooklm_note_name,
                "video_path": video_path,
                "video_title": video_title,
                "summary": summary,
                "status": status,
                "last_error": last_error,
            }
            
            for field, value in field_map.items():
                if value is not None:
                    updates.append(f"{field} = ?")
                    params.append(value)
            
            updates.append("updated_at = ?")
            params.append(now)
            params.append(report_id)
            
            conn.execute(
                f"UPDATE reports SET {', '.join(updates)} WHERE report_id = ?",
                params
            )
            logger.debug(f"Updated report: {report_id}")
        else:
            # Insert new record
            conn.execute(
                """
                INSERT INTO reports (
                    report_id, ticker, period, company_name, pdf_url, pdf_path,
                    pdf_sha256, notebooklm_note_name, video_path, video_title,
                    summary, status, retry_count, last_error, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report_id, ticker, period, company_name, pdf_url, pdf_path,
                    pdf_sha256, notebooklm_note_name, video_path, video_title,
                    summary, status or Status.NEW, 0, last_error, now, now
                )
            )
            logger.debug(f"Created report: {report_id}")
    
    return get_report(report_id)  # type: ignore


def update_status(
    report_id: str,
    status: str,
    error: Optional[str] = None,
    increment_retry: bool = False
) -> Optional[Report]:
    """
    Update the status of a report.
    
    Args:
        report_id: The report ID
        status: New status value
        error: Optional error message
        increment_retry: Whether to increment retry_count
        
    Returns:
        Updated Report object or None if not found
    """
    now = now_iso()
    
    with get_connection() as conn:
        if increment_retry:
            conn.execute(
                """
                UPDATE reports 
                SET status = ?, last_error = ?, retry_count = retry_count + 1, updated_at = ?
                WHERE report_id = ?
                """,
                (status, error, now, report_id)
            )
        else:
            conn.execute(
                """
                UPDATE reports 
                SET status = ?, last_error = ?, updated_at = ?
                WHERE report_id = ?
                """,
                (status, error, now, report_id)
            )
    
    return get_report(report_id)


def list_reports(
    ticker: Optional[str] = None,
    status: Optional[str] = None,
    limit: Optional[int] = None
) -> list[Report]:
    """
    List reports with optional filtering.
    
    Args:
        ticker: Filter by ticker
        status: Filter by status
        limit: Maximum number of results
        
    Returns:
        List of Report objects
    """
    query = "SELECT * FROM reports WHERE 1=1"
    params: list = []
    
    if ticker:
        query += " AND ticker = ?"
        params.append(ticker.upper())
    
    if status:
        query += " AND status = ?"
        params.append(status)
    
    query += " ORDER BY updated_at DESC"
    
    if limit:
        query += " LIMIT ?"
        params.append(limit)
    
    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [Report(**dict(row)) for row in rows]


def count_reports(ticker: Optional[str] = None, status: Optional[str] = None) -> int:
    """
    Count reports with optional filtering.
    
    Args:
        ticker: Filter by ticker
        status: Filter by status
        
    Returns:
        Count of matching reports
    """
    query = "SELECT COUNT(*) FROM reports WHERE 1=1"
    params: list = []
    
    if ticker:
        query += " AND ticker = ?"
        params.append(ticker.upper())
    
    if status:
        query += " AND status = ?"
        params.append(status)
    
    with get_connection() as conn:
        return conn.execute(query, params).fetchone()[0]


def get_reports_for_processing(
    target_status: str,
    ticker: Optional[str] = None,
    max_retries: int = 3,
    limit: Optional[int] = None
) -> list[Report]:
    """
    Get reports that need processing to reach a target status.
    
    Args:
        target_status: The status we want reports to reach
        ticker: Optional ticker filter
        max_retries: Maximum retry attempts before skipping
        limit: Maximum reports to return
        
    Returns:
        List of reports that need processing
    """
    # Define status progression
    status_order = [Status.NEW, Status.PDF_OK, Status.NBLM_OK, Status.VIDEO_OK]
    
    try:
        target_idx = status_order.index(target_status)
    except ValueError:
        logger.error(f"Unknown target status: {target_status}")
        return []
    
    # Get reports that haven't reached target status
    valid_statuses = status_order[:target_idx]
    
    query = """
        SELECT * FROM reports 
        WHERE status IN ({}) 
        AND retry_count < ?
    """.format(",".join("?" * len(valid_statuses)))
    
    params: list = list(valid_statuses) + [max_retries]
    
    if ticker:
        query += " AND ticker = ?"
        params.append(ticker.upper())
    
    query += " ORDER BY created_at"
    
    if limit:
        query += " LIMIT ?"
        params.append(limit)
    
    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        return [Report(**dict(row)) for row in rows]
