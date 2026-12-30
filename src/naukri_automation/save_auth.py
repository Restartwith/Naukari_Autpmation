from pathlib import Path

from playwright.sync_api import sync_playwright


PROJECT_ROOT = Path(__file__).resolve().parents[2]
AUTH_STATE_PATH = PROJECT_ROOT / "auth.json"


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        try:
            context = browser.new_context()
            page = context.new_page()
            page.goto("https://www.naukri.com/")
            input("Log in manually in the browser, then press Enter here...")
            context.storage_state(path=str(AUTH_STATE_PATH))
        finally:
            browser.close()


if __name__ == "__main__":
    main()
