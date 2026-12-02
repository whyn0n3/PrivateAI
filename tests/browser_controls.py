from playwright.sync_api import sync_playwright

from cli.browser import operate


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
        print('Edge: confirmed text, denied click, applied click and verified DOM')
