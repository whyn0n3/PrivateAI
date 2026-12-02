from playwright.sync_api import sync_playwright

from cli.browser import operate, origin, upload_document
from pathlib import Path
from tempfile import TemporaryDirectory


if __name__ == '__main__':
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='msedge')
        page = browser.new_page()
        page.set_content('<label>Имя<input></label><button>Применить</button><output></output>'
                         '<script>document.querySelector("button").onclick=()=>document.querySelector("output").textContent='
                         'document.querySelector("input").value</script>')
        operate(page, 'textbox', 'Имя', 'Тест', lambda _: True)
        operate(page, 'button', 'Применить', None, lambda _: False)
        assert page.locator('output').text_content() == ''
        operate(page, 'button', 'Применить', None, lambda _: True)
        assert page.locator('output').text_content() == 'Тест'
        page.route('https://fixture.invalid/**', lambda route: route.fulfill(content_type='text/html',body='<label>Document<input type="file"></label>'))
        page.goto('https://fixture.invalid/')
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'ok.md'; path.write_text('approved snapshot',encoding='utf8')
            seen = []
            upload_document(page, origin(page.url), 'Document', path, lambda _:False, seen.append)
            assert page.locator('input').evaluate('(e)=>e.files.length') == 0
            def accept(_):
                path.write_text('changed',encoding='utf8'); return True
            upload_document(page, origin(page.url), 'Document', path, accept, seen.append)
            assert page.locator('input').evaluate('(e)=>e.files[0].text()') == seen[-1] == 'approved snapshot'
        print('Edge: confirmed text, denied click, applied click and verified DOM')
