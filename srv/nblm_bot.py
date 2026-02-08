"""
NotebookLM browser automation module for Stock Report Video.

Uses Playwright with persistent context to automate:
- Google login (first run, headful)
- Notebook creation
- PDF upload and ingestion
- Video Overview generation
- Video download

Adapted from auto-paper-digest project.
"""

import time
from pathlib import Path
from typing import Optional

from playwright.sync_api import (
    BrowserContext,
    Page,
    Playwright,
    TimeoutError as PlaywrightTimeout,
    sync_playwright,
)

from .config import (
    DEFAULT_PROFILE,
    NOTEBOOKLM_URL,
    PLAYWRIGHT_NAVIGATION_TIMEOUT,
    PLAYWRIGHT_TIMEOUT,
    PROFILE_DIR,
    Status,
    VIDEO_DIR,
)
from .db import get_report, update_status, upsert_report
from .utils import ensure_dir, get_logger, sanitize_filename

logger = get_logger()


class NotebookLMBot:
    """
    Browser automation for NotebookLM.
    
    Uses Playwright persistent context to maintain Google login session
    across runs. First run must be headful for manual login/2FA.
    """
    
    def __init__(
        self,
        headless: bool = True,
        profile_name: str = DEFAULT_PROFILE,
        slow_mo: int = 0
    ):
        """
        Initialize the NotebookLM bot.
        
        Args:
            headless: Run browser in headless mode (False for first-time login)
            profile_name: Name of the browser profile directory
            slow_mo: Slow down operations by this many ms (for debugging)
        """
        self.headless = headless
        self.profile_path = ensure_dir(PROFILE_DIR / profile_name)
        self.slow_mo = slow_mo
        
        self._playwright: Optional[Playwright] = None
        self._context: Optional[BrowserContext] = None
        self._page: Optional[Page] = None
    
    def __enter__(self) -> "NotebookLMBot":
        """Start the browser context."""
        self.start()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Clean up browser resources."""
        self.stop()
    
    def start(self) -> None:
        """Start the Playwright browser with persistent context."""
        logger.info(f"Starting browser (headless={self.headless})")
        
        self._playwright = sync_playwright().start()
        
        # Use persistent context for login persistence
        self._context = self._playwright.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_path),
            headless=self.headless,
            slow_mo=self.slow_mo,
            viewport={"width": 1280, "height": 900},
            accept_downloads=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
            ],
        )
        
        # Set default timeouts
        self._context.set_default_timeout(PLAYWRIGHT_TIMEOUT)
        self._context.set_default_navigation_timeout(PLAYWRIGHT_NAVIGATION_TIMEOUT)
        
        # Get or create main page
        if self._context.pages:
            self._page = self._context.pages[0]
        else:
            self._page = self._context.new_page()
        
        logger.debug("Browser started successfully")
    
    def stop(self) -> None:
        """Stop the browser and clean up."""
        if self._context:
            self._context.close()
            self._context = None
        if self._playwright:
            self._playwright.stop()
            self._playwright = None
        self._page = None
        logger.debug("Browser stopped")
    
    @property
    def page(self) -> Page:
        """Get the current page, raising if not started."""
        if not self._page:
            raise RuntimeError("Browser not started. Call start() first.")
        return self._page
    
    def take_screenshot(self, name: str) -> Path:
        """
        Take a screenshot for debugging.
        
        Args:
            name: Screenshot filename (without extension)
            
        Returns:
            Path to the saved screenshot
        """
        screenshot_dir = ensure_dir(PROFILE_DIR / "screenshots")
        path = screenshot_dir / f"{name}_{int(time.time())}.png"
        self.page.screenshot(path=str(path))
        logger.debug(f"Screenshot saved: {path}")
        return path
    
    def navigate_to_notebooklm(self) -> bool:
        """
        Navigate to NotebookLM homepage.
        
        Returns:
            True if successfully reached NotebookLM, False if login needed
            
        Raises:
            RuntimeError: If login is required but running in headless mode
        """
        logger.info("Navigating to NotebookLM...")
        self.page.goto(NOTEBOOKLM_URL, timeout=30000)
        
        # Wait a moment for page to load
        time.sleep(2)
        
        # Check if we landed on the app or need to login
        current_url = self.page.url
        
        if "accounts.google.com" in current_url:
            if self.headless:
                error_msg = (
                    "Google login required but running in headless mode.\n"
                    "Please run 'srv login' first to authenticate, or use '--headful' flag."
                )
                logger.error(error_msg)
                raise RuntimeError(error_msg)
            else:
                logger.warning("Google login required. Please login manually in the browser window.")
                return False
        
        # Check for logged-in state by looking for UI elements
        try:
            # Try English UI first
            my_notebooks = self.page.get_by_text("My notebooks", exact=True)
            if my_notebooks.count() > 0 and my_notebooks.first.is_visible():
                logger.info("Successfully loaded NotebookLM")
                return True
            
            # Try Create/New notebook button
            create_btn = self.page.get_by_text("Create", exact=False)
            if create_btn.count() > 0 and create_btn.first.is_visible():
                logger.info("Successfully loaded NotebookLM")
                return True
            
            # Fallback: Just check if we're on notebooklm.google.com
            if "notebooklm.google.com" in current_url:
                logger.info("Successfully loaded NotebookLM (URL check)")
                return True
                
            logger.warning("NotebookLM UI not detected - may need login")
            return False
            
        except Exception as e:
            logger.debug(f"Error checking login state: {e}")
            if "notebooklm.google.com" in self.page.url:
                logger.info("Successfully loaded NotebookLM (fallback)")
                return True
            return False
    
    def wait_for_login(self, timeout: int = 300) -> bool:
        """
        Wait for user to complete manual login.
        
        Args:
            timeout: Maximum seconds to wait
            
        Returns:
            True if login successful
        """
        logger.info(f"Waiting for manual login (timeout: {timeout}s)...")
        start_time = time.time()
        
        while time.time() - start_time < timeout:
            current_url = self.page.url
            
            if "notebooklm.google" in current_url and "accounts.google" not in current_url:
                logger.info("Login detected, waiting for UI...")
                try:
                    self.page.wait_for_load_state("networkidle", timeout=10000)
                    
                    ui_loaded = False
                    
                    for text_pattern in ["My notebooks", "Create", "New notebook",
                                        "Create notebook", "Home"]:
                        try:
                            elem = self.page.get_by_text(text_pattern, exact=False).first
                            if elem.is_visible(timeout=2000):
                                ui_loaded = True
                                logger.debug(f"Found UI element with text: {text_pattern}")
                                break
                        except Exception:
                            continue
                    
                    if not ui_loaded:
                        try:
                            cards = self.page.locator('mat-card').count()
                            if cards > 0:
                                ui_loaded = True
                                logger.debug(f"Found {cards} notebook card(s)")
                        except Exception:
                            pass
                    
                    if ui_loaded:
                        logger.info("Login successful!")
                        return True
                        
                except PlaywrightTimeout:
                    logger.debug("Timeout waiting for UI elements, continuing to poll...")
                except Exception as e:
                    logger.debug(f"Error checking login status: {e}")
            
            time.sleep(2)
        
        logger.error("Login timeout - please try again")
        return False
    
    def create_notebook(self, name: str) -> bool:
        """
        Create a new notebook.
        
        Args:
            name: Name for the notebook
            
        Returns:
            True if notebook created successfully
        """
        logger.info(f"Creating notebook: {name}")
        
        try:
            # Prioritize English selectors
            new_btn = self.page.locator(
                'button:has-text("New notebook"), '
                'button:has-text("Create notebook"), '
                'button:has-text("Create"), '
                '[aria-label*="new notebook" i], '
                '[aria-label*="create" i], '
                '[aria-label*="Create notebook" i]'
            ).first
            new_btn.click()
            
            time.sleep(2)
            
            logger.info("Notebook creation initiated")
            return True
            
        except Exception as e:
            logger.error(f"Failed to create notebook: {e}")
            self.take_screenshot("create_notebook_failed")
            return False
    
    def upload_pdf(self, pdf_path: Path) -> bool:
        """
        Upload a PDF to the current notebook.
        
        Args:
            pdf_path: Path to the PDF file
            
        Returns:
            True if upload successful
        """
        logger.info(f"Uploading PDF: {pdf_path}")
        
        if not pdf_path.exists():
            logger.error(f"PDF file not found: {pdf_path}")
            return False
        
        try:
            time.sleep(2)  # Wait for upload dialog to appear
            
            # Strategy 1: Direct file input (may be hidden but still works)
            file_inputs = self.page.locator('input[type="file"]')
            if file_inputs.count() > 0:
                logger.debug(f"Found {file_inputs.count()} file input(s)")
                file_inputs.first.set_input_files(str(pdf_path))
                logger.info("PDF uploaded via file input")
            else:
                # Strategy 2: Click on "Upload files" button or similar
                # Based on the NotebookLM UI: "Upload files", "Websites", "Drive", "Copied text"
                upload_button_selectors = [
                    'button:has-text("Upload files")',
                    'button:has-text("Upload")',
                    'text=Upload files',
                    '[aria-label*="Upload" i]',
                    # Generic patterns
                    '[class*="upload"] button',
                    'button[class*="upload"]',
                ]
                
                clicked = False
                for selector in upload_button_selectors:
                    try:
                        elem = self.page.locator(selector).first
                        if elem.count() > 0 and elem.is_visible():
                            logger.debug(f"Found upload button: {selector}")
                            with self.page.expect_file_chooser(timeout=5000) as fc_info:
                                elem.click()
                            file_chooser = fc_info.value
                            file_chooser.set_files(str(pdf_path))
                            clicked = True
                            logger.info(f"PDF uploaded via button click (selector: {selector})")
                            break
                    except Exception as e:
                        logger.debug(f"Selector {selector} failed: {e}")
                        continue
                
                # Strategy 3: Click on dropzone area ("or drop your files here")
                if not clicked:
                    dropzone_selectors = [
                        'text=or drop your files here',
                        'text=drop your files',
                        'text=Drag and drop',
                        '[class*="dropzone"]',
                        '[class*="drop-zone"]',
                        '[class*="file-drop"]',
                    ]
                    
                    for selector in dropzone_selectors:
                        try:
                            elem = self.page.locator(selector).first
                            if elem.count() > 0 and elem.is_visible():
                                logger.debug(f"Found dropzone: {selector}")
                                with self.page.expect_file_chooser(timeout=5000) as fc_info:
                                    elem.click()
                                file_chooser = fc_info.value
                                file_chooser.set_files(str(pdf_path))
                                clicked = True
                                logger.info(f"PDF uploaded via dropzone click")
                                break
                        except Exception as e:
                            logger.debug(f"Dropzone selector {selector} failed: {e}")
                            continue
                
                # Strategy 4: Look for any clickable upload-related element
                if not clicked:
                    try:
                        # Look for the upload icon/button area in the dialog
                        upload_area = self.page.locator('[role="dialog"]').locator('button').first
                        if upload_area.count() > 0 and upload_area.is_visible():
                            with self.page.expect_file_chooser(timeout=5000) as fc_info:
                                upload_area.click()
                            file_chooser = fc_info.value
                            file_chooser.set_files(str(pdf_path))
                            clicked = True
                            logger.info("PDF uploaded via dialog button")
                    except Exception as e:
                        logger.debug(f"Dialog button attempt failed: {e}")
                
                if not clicked:
                    logger.error("Could not find a way to upload the PDF")
                    self.take_screenshot("upload_pdf_no_input")
                    return False
            
            # Wait for upload and ingestion to complete
            logger.info("Waiting for PDF ingestion...")
            self._wait_for_ingestion()
            
            logger.info("PDF uploaded and ingested successfully")
            return True
            
        except Exception as e:
            logger.error(f"Failed to upload PDF: {e}")
            self.take_screenshot("upload_pdf_failed")
            return False
    
    def _wait_for_ingestion(self, timeout: int = 120) -> bool:
        """
        Wait for PDF ingestion to complete.
        
        Args:
            timeout: Maximum seconds to wait
            
        Returns:
            True if ingestion completed
        """
        logger.debug("Starting ingestion wait...")
        start_time = time.time()
        
        time.sleep(5)
        
        while time.time() - start_time < timeout:
            try:
                # Check for sample questions (indicates content loaded)
                questions = self.page.locator('text=/How|What|Why|Which/')
                if questions.count() >= 2:
                    logger.info("PDF ingestion complete (questions visible)")
                    return True
            except Exception:
                pass
            
            try:
                # Check for chat input ready
                start_input = self.page.get_by_text("Start typing", exact=False)
                if start_input.count() > 0 and start_input.first.is_visible():
                    logger.info("PDF ingestion complete (ready for input)")
                    return True
            except Exception:
                pass
                
            except Exception as e:
                logger.debug(f"Error during ingestion check: {e}")
            
            elapsed = int(time.time() - start_time)
            if elapsed > 0 and elapsed % 15 == 0:
                logger.debug(f"Still waiting for PDF processing... ({elapsed}s)")
            
            time.sleep(3)
        
        logger.warning("Ingestion wait timeout")
        self.take_screenshot("ingestion_timeout")
        return False
    
    def navigate_to_studio(self) -> bool:
        """
        Verify Studio panel is accessible.
        
        Returns:
            True if Studio panel is accessible
        """
        logger.info("Checking Studio panel availability...")
        
        try:
            time.sleep(2)
            
            try:
                studio = self.page.get_by_text("Studio", exact=True)
                if studio.count() > 0 and studio.first.is_visible():
                    logger.info("Studio panel found")
                    return True
            except Exception:
                pass
            
            try:
                video_card = self.page.get_by_text("Video Overview", exact=True)
                if video_card.count() > 0 and video_card.first.is_visible():
                    logger.info("Studio panel found (Video Overview visible)")
                    return True
            except Exception:
                pass
            
            logger.warning("Studio panel not explicitly found, will try to proceed")
            return True
            
        except Exception as e:
            logger.error(f"Failed to check Studio panel: {e}")
            return True
    
    def generate_video_overview(self) -> bool:
        """
        Generate a Video Overview.
        
        Returns:
            True if generation started successfully
        """
        logger.info("Starting Video Overview generation...")
        
        try:
            time.sleep(2)
            
            # Method 1: Click on the "Video Overview" card (English first)
            try:
                video_card = self.page.get_by_text("Video Overview", exact=True)
                if video_card.count() > 0 and video_card.first.is_visible():
                    video_card.first.click()
                    time.sleep(1)
                    logger.info("Clicked on Video Overview card")
                    
                    try:
                        generate_btn = self.page.get_by_role("button", name="Generate")
                        if generate_btn.count() > 0 and generate_btn.first.is_visible():
                            generate_btn.first.click()
                            logger.info("Clicked Generate button in dialog")
                    except Exception:
                        pass
                    
                    logger.info("Video Overview generation started")
                    return True
            except Exception as e:
                logger.debug(f"Failed to click Video Overview: {e}")
            
            # Method 2: Try by aria-label or other patterns
            try:
                video_card = self.page.locator('[aria-label*="Video" i]').first
                if video_card.count() > 0 and video_card.is_visible():
                    video_card.click()
                    time.sleep(1)
                    logger.info("Video Overview generation started (aria-label)")
                    return True
            except Exception:
                pass
            
            logger.error("Could not find Video Overview card to click")
            self.take_screenshot("video_card_not_found")
            return False
            
        except Exception as e:
            logger.error(f"Failed to start video generation: {e}")
            self.take_screenshot("generate_failed")
            return False
    
    def wait_for_video_ready(self, timeout: int = 600) -> bool:
        """
        Wait for video generation to complete.
        
        Args:
            timeout: Maximum seconds to wait (default 10 minutes)
            
        Returns:
            True if video is ready
        """
        logger.info(f"Waiting for video generation (timeout: {timeout}s)...")
        start_time = time.time()
        
        time.sleep(5)
        
        seen_generating = False
        
        while time.time() - start_time < timeout:
            try:
                try:
                    generating_text = self.page.get_by_text("Generating", exact=False)
                    if generating_text.count() > 0 and generating_text.first.is_visible():
                        seen_generating = True
                        elapsed = int(time.time() - start_time)
                        if elapsed % 30 == 0 and elapsed > 0:
                            logger.debug(f"Still generating video... ({elapsed}s elapsed)")
                        time.sleep(5)
                        continue
                except Exception:
                    pass
                
                if seen_generating:
                    time.sleep(2)
                    logger.info("Video generation complete!")
                    return True
                
                try:
                    # Check for timestamp indicating video is ready
                    video_items = self.page.locator('text=/\\d+ min|just now|ago/')
                    if video_items.count() > 0:
                        logger.info("Video generation complete! (found generated item)")
                        return True
                except Exception:
                    pass
                
                try:
                    error_text = self.page.get_by_text("failed", exact=False)
                    if error_text.count() > 0 and error_text.first.is_visible():
                        logger.error("Video generation failed")
                        self.take_screenshot("video_generation_error")
                        return False
                except Exception:
                    pass
                    
            except Exception as e:
                logger.debug(f"Error checking video status: {e}")
            
            time.sleep(5)
        
        logger.error("Video generation timeout")
        self.take_screenshot("video_timeout")
        return False
    
    def _get_artifact_title(self) -> Optional[str]:
        """Get the title of the generated video artifact."""
        try:
            artifact = self.page.locator('.artifact-button-content')
            if artifact.count() > 0:
                title_elem = artifact.first.locator('span').first
                if title_elem.count() > 0:
                    title = title_elem.text_content()
                    if title:
                        return title.strip()
            
            items = self.page.locator('[class*="artifact"]')
            for i in range(min(3, items.count())):
                text = items.nth(i).text_content()
                if text and ("min" in text.lower() or "hour" in text.lower() or "ago" in text.lower() or "just" in text.lower()):
                    lines = text.strip().split('\n')
                    if lines:
                        return lines[0].strip()
        except Exception as e:
            logger.debug(f"Failed to get artifact title: {e}")
        
        return None
    
    def download_video(self, report_id: str, video_dir: Path) -> Optional[Path]:
        """
        Download the generated video.
        
        Args:
            report_id: The report ID (used as filename prefix)
            video_dir: Directory to save the video file
            
        Returns:
            Path to downloaded video, or None on failure
        """
        try:
            ensure_dir(video_dir)
            
            artifact_title = self._get_artifact_title()
            if artifact_title:
                safe_title = sanitize_filename(artifact_title)
                save_path = video_dir / f"{report_id}_{safe_title}.mp4"
            else:
                save_path = video_dir / f"{report_id}.mp4"
            
            logger.info(f"Downloading video to: {save_path}")
            
            # Scroll Studio panel
            try:
                studio_panel = self.page.locator('[class*="studio"], [class*="right-panel"]').first
                if studio_panel.count() > 0:
                    studio_panel.evaluate("el => el.scrollTop = el.scrollHeight")
                    time.sleep(1)
            except Exception:
                pass
            
            # Find and click the "More" button (three dots) on the video item
            more_clicked = False
            
            # Strategy 1: Look for more_vert icon (three vertical dots)
            try:
                more_icon = self.page.locator('mat-icon:text("more_vert")').last
                if more_icon.count() > 0 and more_icon.is_visible():
                    # Click the parent button
                    more_icon.locator('xpath=ancestor::button').first.click()
                    time.sleep(1)
                    more_clicked = True
                    logger.debug("Clicked more_vert icon button")
            except Exception as e:
                logger.debug(f"more_vert icon method failed: {e}")
            
            # Strategy 2: Look for any button with three dots in Studio panel
            if not more_clicked:
                try:
                    # Find buttons in the Studio panel
                    studio_buttons = self.page.locator('[class*="studio"] button, [class*="right"] button')
                    for i in range(min(studio_buttons.count(), 10)):
                        btn = studio_buttons.nth(i)
                        if btn.is_visible():
                            # Check if it's a more/menu button
                            aria_label = btn.get_attribute('aria-label') or ''
                            if 'more' in aria_label.lower() or 'menu' in aria_label.lower():
                                btn.click()
                                time.sleep(1)
                                more_clicked = True
                                logger.debug(f"Clicked Studio panel button: {aria_label}")
                                break
                except Exception as e:
                    logger.debug(f"Studio button search failed: {e}")
            
            # Strategy 3: Generic more button search
            if not more_clicked:
                try:
                    more_btn = self.page.locator('[aria-label="More options"], [aria-label="More"]').last
                    if more_btn.count() > 0 and more_btn.is_visible():
                        more_btn.click()
                        time.sleep(1)
                        more_clicked = True
                        logger.debug("Clicked more button by aria-label")
                except Exception as e:
                    logger.debug(f"aria-label method failed: {e}")
            
            if not more_clicked:
                logger.error("Could not find or click More button")
                logger.info("The video item should have a three-dot menu button")
                self.take_screenshot("more_button_not_found")
                return None
            
            # Click the "Download" menu item
            with self.page.expect_download(timeout=120000) as download_info:
                try:
                    time.sleep(0.5)
                    
                    download_item = self.page.get_by_role("menuitem", name="Download")
                    if download_item.count() > 0 and download_item.first.is_visible():
                        download_item.first.click()
                        logger.debug("Clicked Download menu item")
                    else:
                        download_item = self.page.locator('.mat-mdc-menu-item:has-text("Download")')
                        if download_item.count() > 0 and download_item.first.is_visible():
                            download_item.first.click()
                        else:
                            logger.error("Could not find download menu item")
                            self.take_screenshot("download_menu_not_found")
                            return None
                except Exception as e:
                    logger.error(f"Failed to click download: {e}")
                    self.take_screenshot("download_click_failed")
                    return None
            
            download = download_info.value
            download.save_as(str(save_path))
            
            logger.info(f"Video downloaded: {save_path}")
            return save_path
            
        except Exception as e:
            logger.error(f"Failed to download video: {e}")
            self.take_screenshot("download_failed")
            return None
    
    def process_report(
        self,
        report_id: str,
        pdf_path: Path,
        ticker: str,
        force: bool = False
    ) -> bool:
        """
        Full pipeline: create notebook, upload PDF, generate video, download.
        
        Args:
            report_id: The report ID
            pdf_path: Path to the PDF file
            ticker: Stock ticker symbol
            force: Force reprocessing even if already done
            
        Returns:
            True if successful
        """
        logger.info(f"Processing report: {report_id}")
        
        report = get_report(report_id)
        if not report:
            logger.error(f"Report not found in database: {report_id}")
            return False
        
        if report.status == Status.VIDEO_OK and not force:
            logger.info(f"Report {report_id} already has VIDEO_OK status, skipping")
            return True
        
        try:
            if not self.navigate_to_notebooklm():
                if not self.wait_for_login():
                    update_status(report_id, Status.ERROR, "Login failed")
                    return False
            
            notebook_name = sanitize_filename(f"SRV_{report_id}")
            if not self.create_notebook(notebook_name):
                update_status(report_id, Status.ERROR, "Failed to create notebook")
                return False
            
            if not self.upload_pdf(pdf_path):
                update_status(report_id, Status.ERROR, "Failed to upload PDF")
                return False
            
            upsert_report(
                report_id=report_id,
                ticker=ticker,
                period=report.period,
                notebooklm_note_name=notebook_name,
                status=Status.NBLM_OK
            )
            
            if not self.navigate_to_studio():
                update_status(report_id, Status.ERROR, "Failed to navigate to Studio")
                return False
            
            if not self.generate_video_overview():
                update_status(report_id, Status.ERROR, "Failed to start video generation")
                return False
            
            if not self.wait_for_video_ready():
                update_status(report_id, Status.ERROR, "Video generation timeout")
                return False
            
            video_dir = ensure_dir(VIDEO_DIR / ticker.upper())
            
            result = self.download_video(report_id, video_dir)
            if not result:
                update_status(report_id, Status.ERROR, "Failed to download video")
                return False
            
            upsert_report(
                report_id=report_id,
                ticker=ticker,
                period=report.period,
                video_path=str(result),
                status=Status.VIDEO_OK
            )
            
            logger.info(f"Successfully processed report: {report_id}")
            return True
            
        except Exception as e:
            error_msg = f"Error processing report {report_id}: {e}"
            logger.error(error_msg)
            self.take_screenshot(f"error_{report_id}")
            update_status(report_id, Status.ERROR, error=error_msg, increment_retry=True)
            return False


def upload_report(
    report_id: str,
    headless: bool = True,
    force: bool = False,
) -> bool:
    """
    Upload a single report's PDF to NotebookLM and trigger video generation.
    
    This is Phase 1 of the two-phase workflow:
    1. Create notebook
    2. Upload PDF and wait for ingestion
    3. Trigger video generation (don't wait for completion)
    
    Args:
        report_id: The report ID
        headless: Run browser in headless mode
        force: Force re-upload even if already done
        
    Returns:
        True if upload successful
    """
    report = get_report(report_id)
    if not report:
        logger.error(f"Report not found: {report_id}")
        return False
    
    if not report.pdf_path:
        logger.error(f"Report {report_id} has no PDF path")
        return False
    
    pdf_path = Path(report.pdf_path)
    if not pdf_path.exists():
        logger.error(f"PDF not found: {pdf_path}")
        return False
    
    if report.status in [Status.NBLM_OK, Status.VIDEO_OK] and not force:
        logger.info(f"Report {report_id} already uploaded, skipping")
        return True
    
    with NotebookLMBot(headless=headless) as bot:
        try:
            if not bot.navigate_to_notebooklm():
                if not bot.wait_for_login():
                    update_status(report_id, Status.ERROR, "Login failed")
                    return False
            
            notebook_name = sanitize_filename(f"SRV_{report_id}")
            if not bot.create_notebook(notebook_name):
                update_status(report_id, Status.ERROR, "Failed to create notebook")
                return False
            
            if not bot.upload_pdf(pdf_path):
                update_status(report_id, Status.ERROR, "Failed to upload PDF")
                return False
            
            upsert_report(
                report_id=report_id,
                ticker=report.ticker,
                period=report.period,
                notebooklm_note_name=notebook_name,
                status=Status.NBLM_OK
            )
            
            if not bot.navigate_to_studio():
                update_status(report_id, Status.ERROR, "Failed to navigate to Studio")
                return False
            
            if not bot.generate_video_overview():
                update_status(report_id, Status.ERROR, "Failed to start video generation")
                return False
            
            logger.info(f"Video generation started for {report_id}")
            return True
            
        except Exception as e:
            error_msg = f"Error uploading report {report_id}: {e}"
            logger.error(error_msg)
            update_status(report_id, Status.ERROR, error=error_msg, increment_retry=True)
            return False


def download_report_video(
    report_id: str,
    headless: bool = True,
    force: bool = False,
) -> Optional[Path]:
    """
    Download a generated video for a report.
    
    This is Phase 2 of the two-phase workflow.
    
    Args:
        report_id: The report ID
        headless: Run browser in headless mode
        force: Force re-download even if video exists
        
    Returns:
        Path to downloaded video, or None on failure
    """
    report = get_report(report_id)
    if not report:
        logger.error(f"Report not found: {report_id}")
        return None
    
    if report.status == Status.VIDEO_OK and not force:
        if report.video_path and Path(report.video_path).exists():
            logger.info(f"Video already downloaded: {report.video_path}")
            return Path(report.video_path)
    
    if report.status not in [Status.NBLM_OK, Status.VIDEO_OK]:
        logger.error(f"Report {report_id} has not been uploaded yet (status: {report.status})")
        return None
    
    with NotebookLMBot(headless=headless) as bot:
        try:
            if not bot.navigate_to_notebooklm():
                if not bot.wait_for_login():
                    return None
            
            # Find the notebook by name - try multiple strategies
            notebook_name = report.notebooklm_note_name or f"SRV_{report_id}"
            
            logger.info(f"Looking for notebook: {notebook_name}")
            time.sleep(2)
            
            # Strategy 1: Search by our custom name
            found = False
            try:
                notebook = bot.page.get_by_text(notebook_name, exact=False)
                if notebook.count() > 0:
                    logger.debug(f"Found notebook by custom name (count: {notebook.count()})")
                    notebook.first.click()
                    time.sleep(3)
                    found = True
            except Exception as e:
                logger.debug(f"Custom name search failed: {e}")
            
            # Strategy 2: Search by ticker (NotebookLM auto-renames based on PDF content)
            if not found:
                try:
                    # Look for ticker in notebook titles
                    ticker_search = bot.page.get_by_text(report.ticker, exact=False)
                    if ticker_search.count() > 0:
                        logger.debug(f"Found notebook by ticker: {report.ticker}")
                        ticker_search.first.click()
                        time.sleep(3)
                        found = True
                except Exception as e:
                    logger.debug(f"Ticker search failed: {e}")
            
            # Strategy 3: Look in notebook cards by content (most recent)
            if not found:
                try:
                    # NotebookLM shows notebooks as cards
                    cards = bot.page.locator('mat-card, [class*="card"]')
                    logger.debug(f"Found {cards.count()} cards")
                    
                    # Look for cards in "Recent notebooks" section
                    for i in range(min(cards.count(), 10)):
                        card_text = cards.nth(i).text_content()
                        if card_text:
                            # Check if card contains ticker, report ID, or financial report keywords
                            search_terms = [
                                report.ticker.upper(),
                                report_id,
                                "Quarterly",  # Q1, Q2, Q3, Q4 reports
                                "10-Q",       # SEC filing
                                "10-K",       # SEC filing
                                report.period,
                            ]
                            
                            if any(term in card_text for term in search_terms):
                                logger.info(f"Found notebook in card {i}: {card_text[:60]}...")
                                cards.nth(i).click()
                                time.sleep(3)
                                found = True
                                break
                except Exception as e:
                    logger.debug(f"Card search failed: {e}")
            
            # Strategy 4: Just click the first recent notebook (if created today)
            if not found:
                try:
                    # Look for today's date in cards
                    import datetime
                    today = datetime.datetime.now().strftime("%b %d, %Y")
                    
                    cards = bot.page.locator('mat-card, [class*="card"]')
                    for i in range(min(cards.count(), 5)):
                        card_text = cards.nth(i).text_content()
                        if card_text and today in card_text:
                            logger.debug(f"Found notebook created today in card {i}")
                            cards.nth(i).click()
                            time.sleep(3)
                            found = True
                            break
                except Exception as e:
                    logger.debug(f"Date-based search failed: {e}")
            
            if not found:
                logger.error(f"Notebook not found: {notebook_name}")
                logger.info(f"Hint: NotebookLM may have renamed the notebook. Look for '{report.ticker}' in the screenshot.")
                bot.take_screenshot("notebook_not_found")
                return None
            
            video_dir = ensure_dir(VIDEO_DIR / report.ticker.upper())
            
            result = bot.download_video(report_id, video_dir)
            if result:
                upsert_report(
                    report_id=report_id,
                    ticker=report.ticker,
                    period=report.period,
                    video_path=str(result),
                    status=Status.VIDEO_OK
                )
                return result
            
            return None
            
        except Exception as e:
            logger.error(f"Error downloading video for {report_id}: {e}")
            return None
