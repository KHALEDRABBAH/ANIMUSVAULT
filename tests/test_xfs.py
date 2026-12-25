import cloudscraper
scraper = cloudscraper.create_scraper(browser='chrome')
url = 'https://datanodes.to/x12n9sxf0dre/It_Takes_Two_--_fitgirl-repacks.site_--_.part01.rar'
data = {
    'op': 'download1',
    'id': 'x12n9sxf0dre',
    'usr_login': '',
    'fname': 'It_Takes_Two_--_fitgirl-repacks.site_--_.part01.rar',
    'referer': '',
    'method_free': 'Free Download'
}
resp = scraper.post(url, data=data)
print("POST STATUS:", resp.status_code)
html = resp.text
open("datanodes_step2.html", "w", encoding="utf-8").write(html)
