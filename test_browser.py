"""Optional UI regression smoke test: Playwright + a local Chromium binary.
Uses only generated color rectangles and synthetic feature vectors."""
import os, tempfile, threading, shutil
from pathlib import Path
from PIL import Image
from playwright.sync_api import sync_playwright
from organizer import Library, Server
from test_organizer import SyntheticEngine, TEST_PASSWORD
from admin_auth import AdminAuth

def run():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); folder=root/'photos'; folder.mkdir()
        lib=Library(root/'db.sqlite',folder,SyntheticEngine())
        for i in range(12):
            im=Image.new('RGB',(640 if i%2 else 480,480 if i%2 else 640),(200+i,20+i,80+i))
            p=folder/f'fixture-{i}.png'; im.save(p); lib.import_photo(p)
        AdminAuth(lib.db).set_password(TEST_PASSWORD)
        server=Server(('127.0.0.1',0),lib); t=threading.Thread(target=server.serve_forever,daemon=True); t.start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.getenv('CHROMIUM') or shutil.which('chromium'),args=['--no-sandbox'])
                for width,height in [(320,720),(390,844),(1366,900)]:
                    page=browser.new_page(viewport={'width':width,'height':height}); errors=[]
                    page.on('pageerror',lambda error:errors.append(str(error)))
                    page.goto(f'http://127.0.0.1:{server.server_port}/')
                    page.locator('#password').fill(TEST_PASSWORD)
                    page.locator('#sign-in').click()
                    page.locator('#peoplegrid .person').first.wait_for()
                    page.locator('[data-action=grouping]').click()
                    page.locator('[data-threshold=75]').click()
                    assert '75%' in page.locator('#threshold-value').inner_text()
                    page.locator('[data-action=save-grouping]').click()
                    page.locator('dialog').wait_for(state='hidden')
                    page.wait_for_function("document.querySelector('[data-action=grouping]').textContent.includes('75%')")
                    page.reload(); page.locator('#peoplegrid .person').first.wait_for()
                    assert '75%' in page.locator('[data-action=grouping]').inner_text()
                    page.locator('[data-action=grouping]').click(); page.locator('[data-threshold=62]').click(); page.locator('[data-action=save-grouping]').click()
                    page.wait_for_function("document.querySelector('[data-action=grouping]').textContent.includes('62%')")
                    page.locator('nav [data-view=photos]').click(); page.locator('.tiles .tile').first.wait_for()
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'),width
                    assert page.locator('.tile').first.bounding_box()['y']<260
                    if width<600: assert page.locator('.tile img').first.bounding_box()['width']>width*.46
                    page.locator('[data-action=size]').click(); assert page.locator('.tiles').get_attribute('data-size')=='compact'
                    page.locator('[data-action=size]').click(); assert page.locator('.tiles').get_attribute('data-size')=='single'
                    page.locator('[data-action=size]').click(); assert page.locator('.tiles').get_attribute('data-size')=='large'
                    page.locator('[data-action=fit]').click(); assert page.locator('.tiles').get_attribute('data-fit')=='fit'
                    page.locator('[data-action=labels]').click(); assert page.locator('.tiles').get_attribute('data-labels')=='on'
                    page.reload(); page.locator('#peoplegrid').wait_for(); page.locator('nav [data-view=photos]').click(); page.locator('.tiles').wait_for(); assert page.locator('.tiles').get_attribute('data-fit')=='fit'; assert page.locator('.tiles').get_attribute('data-labels')=='on'
                    page.locator('.tile>button').first.click(); page.locator('dialog.viewer .preview').wait_for()
                    assert page.locator('.viewer-stage').bounding_box()['height']>height*.85
                    assert page.locator('#viewer-info').is_hidden()
                    page.evaluate("""() => { window.sharedFiles=[]; Object.defineProperty(navigator,'canShare',{configurable:true,value:({files})=>files.length===1});Object.defineProperty(navigator,'share',{configurable:true,value:({files})=>{window.sharedFiles.push({name:files[0].name,type:files[0].type,size:files[0].size});return Promise.resolve();}}); }""")
                    page.locator('[data-action=sources]').click();assert page.locator('#viewer-sources').is_visible()
                    page.wait_for_function("!document.querySelector('[data-action=share-search-copy]').disabled")
                    assert page.evaluate('sharedFiles.length')==0
                    page.locator('[data-action=share-search-copy]').click()
                    assert page.evaluate('sharedFiles.length')==1 and page.evaluate('sharedFiles[0].type')=='image/jpeg'
                    page.locator('#research-status').select_option('probable_source');page.locator('[data-action=research-save]').click();page.wait_for_function("document.querySelector('#share-status').textContent.includes('saved')")
                    page.locator('#source-title').fill('Example publication');page.locator('#source-provider').select_option('TinEye')
                    page.locator('#source-url').fill('https://example.org/source');page.locator('#source-note').fill('Example source')
                    page.locator('[data-action=source-save]').click();page.locator('.source-row').wait_for()
                    assert page.locator('.source-row a').get_attribute('href')=='https://example.org/source'
                    assert page.locator('.source-row a').inner_text()=='Example publication'
                    assert page.locator('#research-status').input_value()=='probable_source'
                    page.locator('[data-action=sources]').click();assert page.locator('#viewer-sources').is_hidden()
                    page.locator('[data-action=info]').click(); assert page.locator('#viewer-info').is_visible(); assert page.locator('[data-correct]').count()==1
                    page.locator('[data-action=info]').click(); page.locator('[data-action=photo-next]').click(); page.wait_for_function("document.querySelector('.viewer-position').textContent.startsWith('2/')")
                    page.keyboard.press('ArrowLeft'); page.wait_for_function("document.querySelector('.viewer-position').textContent.startsWith('1/')")
                    page.keyboard.press('Escape'); page.locator('dialog').wait_for(state='hidden')
                    page.locator('[data-file-id]').first.check(); page.locator('#file-selection').wait_for()
                    page.locator('[data-action=file-move]').click(); page.locator('#file-destination').fill('sorted')
                    page.locator('[data-action=file-save-move]').click(); page.locator('dialog').wait_for(state='hidden')
                    page.locator('#file-selection').wait_for(state='hidden'); page.locator('[data-file-id]').first.check()
                    page.once('dialog',lambda d:d.accept()); page.locator('[data-action=file-trash]').click()
                    page.locator('#file-selection').wait_for(state='hidden');page.locator('[data-action=file-trash-toggle]').click()
                    page.locator('[data-file-id]').first.check();page.once('dialog',lambda d:d.accept());page.locator('[data-action=file-restore]').click()
                    page.locator('#file-selection').wait_for(state='hidden');page.locator('[data-action=file-trash-toggle]').click()
                    # Detect and clean an identical copy; preserve the indexed photo.
                    keeper=next(p for p in folder.rglob('fixture-*.png') if '.people-organizer-trash' not in p.parts)
                    duplicate=folder/f'duplicate-{width}.png'; shutil.copyfile(keeper,duplicate);lib.import_photo(duplicate)
                    page.locator('nav [data-view=cleanup]').click();page.locator('[data-cleanup-id]').first.wait_for()
                    page.locator('#cleanup-rule').select_option('duplicate');page.locator('[data-action=cleanup-auto]').click()
                    assert page.locator('#cleanup-selection').is_visible()
                    page.once('dialog',lambda d:d.accept());page.locator('[data-action=cleanup-trash]').click();page.locator('#cleanup-selection').wait_for(state='hidden');assert not duplicate.exists()
                    page.locator('[data-action=cleanup-filter][data-kind=trash]').click();page.locator('[data-cleanup-id]').first.wait_for();page.locator('[data-cleanup-id]').first.check()
                    page.once('dialog',lambda d:d.accept());page.locator('[data-action=cleanup-restore]').click();page.locator('#cleanup-selection').wait_for(state='hidden');assert duplicate.exists();duplicate.unlink()
                    page.locator('nav [data-view=people]').click();page.locator('#peoplegrid .person').first.click();page.locator('[data-action=group-files]').click();page.locator('[data-file-id]').first.check();assert page.locator('#file-selection').is_visible();page.locator('[data-action=group-files]').click()
                    page.locator('nav [data-view=people]').click(); page.locator('#peoplegrid .person').first.click(); page.locator('#selection').wait_for(state='hidden'); page.locator('[data-face]').first.check(); assert page.locator('#selection').is_visible(); page.locator('[data-action=clear]').click(); assert page.locator('#selection').is_hidden()
                    page.locator('nav [data-view=settings]').click();page.locator('[data-action=logout]').click();page.locator('#login-form').wait_for();assert page.url.endswith('/login')
                    assert not errors,errors
                    print(f'PASS {width}x{height}: gallery, sizing, persisted preferences, full-screen preview, navigation, face controls, selection, no JS errors')
                    page.close()
                browser.close()
        finally: server.shutdown(); server.server_close(); t.join()
if __name__=='__main__':run()
