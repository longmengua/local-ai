"""A dedicated Chrome profile. Page content is only an observation."""

from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext, Page, Playwright, Route


class DesktopBrowser:
    def __init__(self, profile: Path):
        self.profile = profile
        self.engine: Playwright | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None
        self.origins: set[tuple[str, str, int]] = set()

    @staticmethod
    def origin(value: str) -> tuple[str, str, int]:
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            raise ValueError("Only HTTP(S) addresses are available")
        return url.scheme, url.hostname, url.port or (443 if url.scheme == "https" else 80)

    async def request(self, route: "Route") -> None:
        try:
            allowed = self.origin(route.request.url) in self.origins
        except ValueError:
            allowed = False
        if allowed:
            await route.continue_()
        else:
            await route.abort()

    async def navigate(self, url: str) -> dict[str, Any]:
        origin = self.origin(url)
        if self.context is None:
            from playwright.async_api import async_playwright

            self.engine = await async_playwright().start()
            try:
                self.context = await self.engine.chromium.launch_persistent_context(
                    self.profile, channel="chrome", headless=False, chromium_sandbox=True,
                    accept_downloads=True, service_workers="block", timeout=15000,
                )
                await self.context.route("**/*", self.request)
            except BaseException:
                await self.close()
                raise
        self.origins = {origin}
        self.page = self.context.pages[0] if self.context.pages else await self.context.new_page()
        response = await self.page.goto(url, wait_until="domcontentloaded", timeout=12000)
        return {**await self.inspect(), "http_status": response.status if response else None}

    def current(self) -> "Page":
        if self.page is None or self.page.is_closed() or self.origin(self.page.url) not in self.origins:
            raise ValueError("No verified tab or the tab navigated outside its approved origin")
        return self.page

    async def inspect(self) -> dict[str, Any]:
        page = self.current()
        return {"verified": True, "url": page.url, "title": await page.title(), "observed_at": datetime.now(UTC).isoformat(),
                "text": (await page.locator("body").inner_text(timeout=5000))[:12000]}

    async def fill(self, selector: str, value: str) -> dict[str, Any]:
        element = self.current().locator(selector)
        await element.fill(value, timeout=5000)
        return {"verified": await element.input_value(timeout=3000) == value, "selector": selector}

    async def click(self, selector: str) -> dict[str, Any]:
        page = self.current()
        await page.locator(selector).click(timeout=5000)
        return await self.inspect()

    async def download(self, selector: str) -> bytes:
        page = self.current()
        async with page.expect_download(timeout=10000) as download:
            await page.locator(selector).click(timeout=5000)
        item = await download.value
        if self.origin(item.url) not in self.origins:
            raise PermissionError("Download left the approved origin")
        payload = await item.path()
        with payload.open("rb") as file:
            return file.read(512 * 1024 + 1)

    async def close(self) -> None:
        context, engine = self.context, self.engine
        self.context = self.engine = self.page = None
        self.origins.clear()
        if context is not None:
            await context.close()
        if engine is not None:
            await engine.stop()
