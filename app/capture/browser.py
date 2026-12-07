"""Playwright Chromium capture of the local demo portal.

Only the configured loopback origin and API path prefix is observed. No
arbitrary navigation, no private network access, no auth bypass.
"""
from __future__ import annotations

import time

from app import config
from app.capture.network_capture import NetworkCollector
from app.models.schemas import Trace


async def capture_portal(
    base_url: str | None = None,
    portal_path: str = "/demo/portal.html?autorun=1",
    headless: bool = True,
    wait_timeout_ms: int = 30000,
    session: str = "",
) -> list[Trace]:
    """Open the demo portal in Chromium and return paired API traces."""
    from playwright.async_api import async_playwright

    base_url = (base_url or config.default_base_url()).rstrip("/")
    if not config.is_loopback_url(base_url):
        raise ValueError("Capture is restricted to loopback origins (127.0.0.1 / localhost).")

    collector = NetworkCollector(
        allowed_origin=base_url,
        allowed_prefix=config.allowed_path_prefix(),
        session=session,
    )

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=headless)
        try:
            page = await browser.new_page()
            page.on("request", collector.on_request)
            page.on("response", collector.on_response)

            target = base_url + portal_path
            await page.goto(target, wait_until="domcontentloaded", timeout=wait_timeout_ms)
            try:
                await page.wait_for_function(
                    "window.__civicflow_done === true", timeout=wait_timeout_ms
                )
            except Exception:
                # Portal did not signal completion; keep whatever was captured.
                pass
            # Allow in-flight response handlers to finish.
            deadline = time.time() + 5
            while collector.pending and time.time() < deadline:
                await page.wait_for_timeout(100)
            await page.wait_for_timeout(300)
            await collector.drain()
        finally:
            await browser.close()

    return collector.finish()
