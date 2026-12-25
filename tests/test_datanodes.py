from playwright.sync_api import sync_playwright
p = sync_playwright().start()
b = p.chromium.launch(headless=True)
c = b.new_context(user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36', accept_downloads=True)
page = c.new_page()
page.goto('https://datanodes.to/r6nzreaywlhk/AC3R_--_fitgirl-repacks.site_--_.part01.rar', wait_until='domcontentloaded')
print('Clicking method_free...')
page.locator('#method_free').first.click()
page.wait_for_timeout(2000)
print('Clicking method_free again...')
try:
    page.locator('#method_free').first.click()
except:
    pass
print('Waiting for Start Download...')
for _ in range(15):
    page.wait_for_timeout(1000)
    try:
        if page.locator('button:has-text("Start Download")').first.is_visible():
            print('Start Download visible')
            break
        elif page.locator('#downloadbtn').first.is_visible():
            print('downloadbtn visible')
            break
    except: pass
print('Clicking downloadbtn...')
try:
    page.locator('button#downloadbtn, button:has-text("Start Download")').first.click()
except Exception as e:
    print(e)
page.wait_for_timeout(5000)
with open('page3.html', 'w', encoding='utf-8') as f:
    f.write(page.content())
b.close()
p.stop()
