import os
from playwright.sync_api import sync_playwright
import time

def test_turnstile():
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir="test_profile",
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
        page = context.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
        print("Navigating...")
        page.goto("https://datanodes.to/x12n9sxf0dre/It_Takes_Two_--_fitgirl-repacks.site_--_.part01.rar", timeout=60000)
        print("Loaded!")
        try:
            page.locator("button:has-text('Free Download')").first.click(timeout=5000)
            print("Clicked Free Download")
        except: pass
        time.sleep(15)
        try:
            page.locator("button:has-text('Start Download')").first.click(timeout=5000)
            print("Clicked Start Download")
        except: pass
        time.sleep(10)
        print("Final URL:", page.url)
        context.close()

if __name__ == '__main__':
    test_turnstile()
