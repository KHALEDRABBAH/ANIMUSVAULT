import logging
logging.basicConfig(level=logging.INFO)
from engine.browser_handler import BrowserExtractor
from PySide6.QtWidgets import QApplication
import sys
app = QApplication(sys.argv)
extractor = BrowserExtractor('https://datanodes.to/r6nzreaywlhk/AC3R_--_fitgirl-repacks.site_--_.part01.rar', headless=False)
res = extractor._extract_datanodes()
if not res.success:
    with open('final_page.html', 'w', encoding='utf-8') as f:
        f.write(extractor._last_page_content if hasattr(extractor, '_last_page_content') else 'no content')
print(f'Result: {res.original_url} -> {res.direct_url} (Error: {res.error})')

