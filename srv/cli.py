"""
CLI module for Stock Report Video.

Provides commands for importing PDFs, running NotebookLM automation,
and downloading generated videos.
"""

import sys
from pathlib import Path
from typing import Optional

import click

from .config import Status, ensure_directories
from .db import init_db, list_reports, count_reports, get_report
from .utils import generate_report_id, get_logger, setup_logging


# =============================================================================
# CLI Group
# =============================================================================

@click.group()
@click.option("--debug", is_flag=True, help="Enable debug logging")
@click.pass_context
def main(ctx: click.Context, debug: bool) -> None:
    """
    Stock Report Video - Generate NotebookLM video overviews from financial reports.
    
    Run 'srv COMMAND --help' for more information on a command.
    """
    ctx.ensure_object(dict)
    setup_logging(debug=debug)
    ensure_directories()
    init_db()


# =============================================================================
# Import Command
# =============================================================================

@main.command()
@click.option("--local", "-l", type=click.Path(exists=True), help="Local PDF file path")
@click.option("--url", "-u", type=str, help="URL to download PDF from")
@click.option("--ticker", "-t", type=str, help="Stock ticker symbol (auto-detected from filename if not provided)")
@click.option("--period", "-p", type=str, help="Report period (auto-detected from filename if not provided)")
@click.option("--company", "-c", type=str, help="Company name (optional)")
@click.option("--force", "-f", is_flag=True, help="Force re-import even if file exists")
def import_pdf(
    local: Optional[str],
    url: Optional[str],
    ticker: Optional[str],
    period: Optional[str],
    company: Optional[str],
    force: bool
) -> None:
    """
    Import a financial report PDF.
    
    Supports both local files and URLs. The PDF will be copied/downloaded
    to the data directory and tracked in the database.
    
    Ticker and period are auto-detected from the filename if not provided.
    Supported filename patterns:
    - AAPL_10K_2024.pdf
    - TSLA-Q4-2024.pdf
    - MSFT_annual_report_2024.pdf
    
    Examples:
    
        srv import-pdf --local ~/Downloads/AAPL_10K_2024.pdf
        
        srv import-pdf --local ~/Downloads/report.pdf --ticker AAPL --period 2024-10K
        
        srv import-pdf --url "https://example.com/report.pdf" --ticker TSLA --period 2024-Q4
    """
    from .pdf_handler import import_pdf as do_import
    from .utils import extract_info_from_filename
    
    logger = get_logger()
    
    if not local and not url:
        click.echo("Error: Must specify either --local or --url", err=True)
        sys.exit(1)
    
    if local and url:
        click.echo("Error: Cannot specify both --local and --url", err=True)
        sys.exit(1)
    
    source = local if local else url
    filename = Path(source).name if local else url.split("/")[-1] if url else ""  # type: ignore
    
    # Auto-detect ticker and period from filename if not provided
    detected_ticker, detected_period = extract_info_from_filename(filename)
    
    if not ticker:
        if detected_ticker:
            ticker = detected_ticker
            click.echo(f"📋 Auto-detected ticker: {ticker}")
        else:
            click.echo("Error: Could not detect ticker from filename. Please specify --ticker", err=True)
            sys.exit(1)
    
    if not period:
        if detected_period:
            period = detected_period
            click.echo(f"📋 Auto-detected period: {period}")
        else:
            click.echo("Error: Could not detect period from filename. Please specify --period", err=True)
            sys.exit(1)
    
    report_id = generate_report_id(ticker, period)
    
    click.echo(f"Importing PDF for {report_id}...")
    
    result = do_import(
        source=source,  # type: ignore
        ticker=ticker,
        period=period,
        company_name=company,
        force=force
    )
    
    if result:
        click.echo(f"✅ Successfully imported: {result}")
        click.echo(f"   Report ID: {report_id}")
    else:
        click.echo("❌ Failed to import PDF", err=True)
        sys.exit(1)


# =============================================================================
# Login Command
# =============================================================================

@main.command()
def login() -> None:
    """
    Open browser for Google login to NotebookLM.
    
    Use this command for first-time setup to authenticate
    with your Google account. The session will be saved
    for future headless runs.
    """
    from .nblm_bot import NotebookLMBot
    
    click.echo("Opening browser for Google login...")
    click.echo("Please complete the login in the browser window.")
    
    with NotebookLMBot(headless=False) as bot:
        if bot.navigate_to_notebooklm():
            click.echo("✅ Already logged in!")
        else:
            if bot.wait_for_login():
                click.echo("✅ Login successful! Session saved.")
            else:
                click.echo("❌ Login failed or timed out.", err=True)
                sys.exit(1)


# =============================================================================
# Upload Command
# =============================================================================

@main.command()
@click.option("--ticker", "-t", type=str, help="Filter by ticker symbol")
@click.option("--report-id", "-r", type=str, help="Specific report ID to upload")
@click.option("--headful", is_flag=True, help="Show browser window (for debugging)")
@click.option("--force", "-f", is_flag=True, help="Force re-upload even if already done")
@click.option("--max", "-m", "max_reports", type=int, help="Maximum reports to process")
def upload(
    ticker: Optional[str],
    report_id: Optional[str],
    headful: bool,
    force: bool,
    max_reports: Optional[int]
) -> None:
    """
    Upload PDFs to NotebookLM and trigger video generation.
    
    This is Phase 1 of the video generation workflow.
    After running this, wait a few minutes for videos to generate,
    then run 'srv download-video' to download them.
    
    Examples:
    
        srv upload --ticker AAPL --headful
        
        srv upload --report-id AAPL_2024-Q4 --headful
    """
    from .nblm_bot import upload_report
    
    logger = get_logger()
    
    if report_id:
        # Process single report
        report = get_report(report_id)
        if not report:
            click.echo(f"Error: Report not found: {report_id}", err=True)
            sys.exit(1)
        reports = [report]
    else:
        # Get reports by ticker or all
        reports = list_reports(ticker=ticker, status=Status.PDF_OK)
        
        if not reports and not force:
            # Also check for NBLM_OK status if force is specified
            click.echo(f"No reports ready for upload (status: PDF_OK)")
            return
    
    if max_reports:
        reports = reports[:max_reports]
    
    if not reports:
        click.echo("No reports to process.")
        return
    
    click.echo(f"Processing {len(reports)} report(s)...")
    
    success = 0
    failure = 0
    
    for report in reports:
        if report.status in [Status.NBLM_OK, Status.VIDEO_OK] and not force:
            click.echo(f"⏭️  Skipping {report.report_id} (already uploaded)")
            success += 1
            continue
        
        click.echo(f"📤 Uploading {report.report_id}...")
        
        result = upload_report(
            report_id=report.report_id,
            headless=not headful,
            force=force
        )
        
        if result:
            click.echo(f"   ✅ Video generation started")
            success += 1
        else:
            click.echo(f"   ❌ Failed")
            failure += 1
    
    click.echo(f"\nComplete: {success} success, {failure} failed")
    
    if success > 0:
        click.echo("\n💡 Video generation takes a few minutes. Run 'srv download-video' later to download.")


# =============================================================================
# Download Video Command
# =============================================================================

@main.command("download-video")
@click.option("--ticker", "-t", type=str, help="Filter by ticker symbol")
@click.option("--report-id", "-r", type=str, help="Specific report ID to download")
@click.option("--headful", is_flag=True, help="Show browser window (for debugging)")
@click.option("--force", "-f", is_flag=True, help="Force re-download even if video exists")
@click.option("--max", "-m", "max_reports", type=int, help="Maximum reports to process")
def download_video(
    ticker: Optional[str],
    report_id: Optional[str],
    headful: bool,
    force: bool,
    max_reports: Optional[int]
) -> None:
    """
    Download generated videos from NotebookLM.
    
    This is Phase 2 of the video generation workflow.
    Run this after 'srv upload' and waiting for videos to generate.
    
    Examples:
    
        srv download-video --ticker AAPL --headful
        
        srv download-video --report-id AAPL_2024-Q4 --headful
    """
    from .nblm_bot import download_report_video
    
    logger = get_logger()
    
    if report_id:
        report = get_report(report_id)
        if not report:
            click.echo(f"Error: Report not found: {report_id}", err=True)
            sys.exit(1)
        reports = [report]
    else:
        # Get reports that have been uploaded but not yet downloaded
        reports = list_reports(ticker=ticker, status=Status.NBLM_OK)
        
        if force:
            # Also include VIDEO_OK reports if force is specified
            video_ok_reports = list_reports(ticker=ticker, status=Status.VIDEO_OK)
            reports.extend(video_ok_reports)
    
    if max_reports:
        reports = reports[:max_reports]
    
    if not reports:
        click.echo("No reports ready for video download (status: NBLM_OK)")
        return
    
    click.echo(f"Processing {len(reports)} report(s)...")
    
    success = 0
    failure = 0
    
    for report in reports:
        if report.status == Status.VIDEO_OK and not force:
            if report.video_path and Path(report.video_path).exists():
                click.echo(f"⏭️  Skipping {report.report_id} (video already downloaded)")
                success += 1
                continue
        
        click.echo(f"📥 Downloading video for {report.report_id}...")
        
        result = download_report_video(
            report_id=report.report_id,
            headless=not headful,
            force=force
        )
        
        if result:
            click.echo(f"   ✅ Downloaded: {result}")
            success += 1
        else:
            click.echo(f"   ❌ Failed")
            failure += 1
    
    click.echo(f"\nComplete: {success} success, {failure} failed")


# =============================================================================
# Status Command
# =============================================================================

@main.command()
@click.option("--ticker", "-t", type=str, help="Filter by ticker symbol")
@click.option("--status", "-s", "filter_status", type=str, help="Filter by status")
@click.option("--limit", "-n", type=int, default=20, help="Maximum reports to show")
def status(
    ticker: Optional[str],
    filter_status: Optional[str],
    limit: int
) -> None:
    """
    Show status of reports in the database.
    
    Lists reports with their current processing status.
    
    Examples:
    
        srv status
        
        srv status --ticker AAPL
        
        srv status --status ERROR
    """
    reports = list_reports(ticker=ticker, status=filter_status, limit=limit)
    
    if not reports:
        click.echo("No reports found.")
        return
    
    # Status counts
    total = count_reports(ticker=ticker)
    new_count = count_reports(ticker=ticker, status=Status.NEW)
    pdf_ok_count = count_reports(ticker=ticker, status=Status.PDF_OK)
    nblm_ok_count = count_reports(ticker=ticker, status=Status.NBLM_OK)
    video_ok_count = count_reports(ticker=ticker, status=Status.VIDEO_OK)
    error_count = count_reports(ticker=ticker, status=Status.ERROR)
    
    click.echo(f"\n📊 Status Summary:")
    click.echo(f"   Total: {total}")
    click.echo(f"   NEW: {new_count} | PDF_OK: {pdf_ok_count} | NBLM_OK: {nblm_ok_count} | VIDEO_OK: {video_ok_count} | ERROR: {error_count}")
    click.echo()
    
    # Status icons
    status_icons = {
        Status.NEW: "⚪",
        Status.PDF_OK: "📄",
        Status.NBLM_OK: "⏳",
        Status.VIDEO_OK: "🎬",
        Status.ERROR: "❌",
    }
    
    click.echo("Reports:")
    click.echo("-" * 70)
    
    for report in reports:
        icon = status_icons.get(report.status, "❓")
        company = f" ({report.company_name})" if report.company_name else ""
        click.echo(f"{icon} {report.report_id:<25} {report.status:<10} {report.ticker}{company}")
        
        if report.last_error:
            click.echo(f"   └── Error: {report.last_error[:50]}...")


# =============================================================================
# List Command
# =============================================================================

@main.command("list")
@click.option("--ticker", "-t", type=str, help="Filter by ticker symbol")
@click.option("--limit", "-n", type=int, default=50, help="Maximum reports to show")
def list_cmd(ticker: Optional[str], limit: int) -> None:
    """
    List all reports in the database.
    
    Examples:
    
        srv list
        
        srv list --ticker AAPL
    """
    reports = list_reports(ticker=ticker, limit=limit)
    
    if not reports:
        click.echo("No reports found.")
        return
    
    click.echo(f"\n{'Report ID':<30} {'Ticker':<8} {'Period':<12} {'Status':<10} {'Company'}")
    click.echo("-" * 90)
    
    for report in reports:
        company = report.company_name[:25] + "..." if report.company_name and len(report.company_name) > 28 else (report.company_name or "-")
        click.echo(f"{report.report_id:<30} {report.ticker:<8} {report.period:<12} {report.status:<10} {company}")


# =============================================================================
# Run Command (Full Pipeline)
# =============================================================================

@main.command()
@click.option("--ticker", "-t", type=str, help="Filter by ticker symbol")
@click.option("--report-id", "-r", type=str, help="Specific report ID to process")
@click.option("--headful", is_flag=True, help="Show browser window")
@click.option("--force", "-f", is_flag=True, help="Force reprocessing")
def run(
    ticker: Optional[str],
    report_id: Optional[str],
    headful: bool,
    force: bool
) -> None:
    """
    Run the full pipeline: upload → wait → download.
    
    This command runs both upload and download in sequence,
    waiting for video generation to complete.
    
    Examples:
    
        srv run --report-id AAPL_2024-Q4 --headful
        
        srv run --ticker AAPL --headful
    """
    from .nblm_bot import NotebookLMBot
    
    logger = get_logger()
    
    if report_id:
        report = get_report(report_id)
        if not report:
            click.echo(f"Error: Report not found: {report_id}", err=True)
            sys.exit(1)
        reports = [report]
    else:
        reports = list_reports(ticker=ticker, status=Status.PDF_OK)
    
    if not reports:
        click.echo("No reports ready for processing (status: PDF_OK)")
        return
    
    click.echo(f"Processing {len(reports)} report(s) through full pipeline...")
    
    success = 0
    failure = 0
    
    with NotebookLMBot(headless=not headful) as bot:
        for report in reports:
            if report.status == Status.VIDEO_OK and not force:
                click.echo(f"⏭️  Skipping {report.report_id} (already completed)")
                success += 1
                continue
            
            if not report.pdf_path:
                click.echo(f"❌ {report.report_id}: No PDF path")
                failure += 1
                continue
            
            pdf_path = Path(report.pdf_path)
            if not pdf_path.exists():
                click.echo(f"❌ {report.report_id}: PDF not found: {pdf_path}")
                failure += 1
                continue
            
            click.echo(f"🚀 Processing {report.report_id}...")
            
            result = bot.process_report(
                report_id=report.report_id,
                pdf_path=pdf_path,
                ticker=report.ticker,
                force=force
            )
            
            if result:
                click.echo(f"   ✅ Complete!")
                success += 1
            else:
                click.echo(f"   ❌ Failed")
                failure += 1
    
    click.echo(f"\n🏁 Pipeline complete: {success} success, {failure} failed")


if __name__ == "__main__":
    main()
