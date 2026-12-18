"""Check local report assets, controls, image dialog and desktop/mobile layouts.

Uses installed Chrome and websocket-client (optional test-only dependency in
build/ao-report-browser). Does not touch the user's browser profile.
"""
from pathlib import Path
import argparse,base64,json,subprocess,sys,time,urllib.request
from html.parser import HTMLParser

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'build/ao-report-browser'))
import websocket

class Assets(HTMLParser):
    def __init__(self):super().__init__();self.paths=[]
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='img' and attrs.get('src'):self.paths.append(attrs['src'])

def check(report):
    report=report.resolve();parsed=Assets();parsed.feed(report.read_text(encoding='utf-8'))
    for source in parsed.paths:assert (report.parent/source).is_file(),source
    screenshots=ROOT/'build/ao-visual-report-20261214/browser-check';screenshots.mkdir(exist_ok=True)
    profile=screenshots/('profile-'+str(time.time_ns()))
    chrome=Path('C:/Program Files/Google/Chrome/Application/chrome.exe')
    browser=subprocess.Popen([str(chrome),'--headless=new','--disable-gpu','--no-first-run',
        '--no-default-browser-check','--disable-background-networking','--remote-debugging-port=0',
        '--user-data-dir='+str(profile),'about:blank'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW)
    ws=None;counter=0
    try:
        active=profile/'DevToolsActivePort'
        deadline=time.monotonic()+30
        while not active.is_file():
            assert time.monotonic()<deadline,'Chrome debugging port unavailable'
            time.sleep(.1)
        port=int(active.read_text().splitlines()[0])
        targets=json.load(urllib.request.urlopen('http://127.0.0.1:%d/json/list'%port))
        target=next(t for t in targets if t['type']=='page')
        ws=websocket.create_connection(target['webSocketDebuggerUrl'],timeout=20,suppress_origin=True)
        def call(method,params=None):
            nonlocal counter
            counter+=1;request_id=counter
            ws.send(json.dumps({'id':request_id,'method':method,'params':params or {}}))
            while True:
                response=json.loads(ws.recv())
                if response.get('id')==request_id:
                    assert 'error' not in response,response
                    return response.get('result',{})
        def evaluate(code):
            result=call('Runtime.evaluate',{'expression':code,'returnByValue':True})
            assert 'exceptionDetails' not in result,result
            return result.get('result',{}).get('value')
        def wait(expression):
            deadline=time.monotonic()+30
            while not evaluate(expression):
                assert time.monotonic()<deadline,expression
                time.sleep(.1)
        def screenshot(name):
            image=call('Page.captureScreenshot',{'format':'png','captureBeyondViewport':False})
            (screenshots/name).write_bytes(base64.b64decode(image['data']))
        call('Page.enable');call('Runtime.enable')
        call('Emulation.setDeviceMetricsOverride',{'width':1440,'height':1100,'deviceScaleFactor':1,'mobile':False})
        call('Page.navigate',{'url':report.as_uri()})
        wait("document.readyState==='complete' && !!window.__aoReport")
        assert evaluate("document.querySelectorAll('.case').length")==8
        assert evaluate("document.querySelectorAll('#layers button').length")==3
        evaluate("document.querySelector('.case').scrollIntoView({behavior:'instant',block:'start'})")
        wait("[...document.querySelector('.case .main-grid').querySelectorAll('img')].every(i=>i.complete&&i.naturalWidth===1280)")
        assert evaluate('document.documentElement.scrollWidth<=innerWidth')
        screenshot('desktop-color.png')
        evaluate("document.querySelector('[data-layer=ao]').click()")
        assert evaluate("document.querySelectorAll('.shot:not([hidden])').length")==32
        assert evaluate("[...document.querySelectorAll('#states button')].every(b=>b.disabled)")
        assert evaluate("document.querySelector('#states [data-state=on]').getAttribute('aria-pressed')==='true'")
        wait("[...document.querySelector('.case .main-grid').querySelectorAll('.shot:not([hidden]) img')].every(i=>i.complete&&i.naturalWidth===1280)")
        screenshot('desktop-ao.png')
        evaluate("document.querySelector('[data-layer=indirect]').click();document.querySelector('#states [data-state=off]').click()")
        assert evaluate("document.querySelectorAll('.shot:not([hidden])').length")==32
        assert evaluate("[...document.querySelectorAll('.shot:not([hidden])')].every(f=>f.dataset.state==='off')")
        evaluate("document.querySelector('.shot:not([hidden]) .image-button').click()")
        wait("document.getElementById('viewer').open && document.getElementById('viewer-image').naturalWidth>0")
        assert evaluate("document.getElementById('viewer-image').src.includes('-indirect')")
        evaluate("document.getElementById('close-viewer').click()")
        assert not evaluate("document.getElementById('viewer').open")
        evaluate("document.querySelector('[data-layer=color]').click();document.querySelector('#states [data-state=all]').click()")
        call('Emulation.setDeviceMetricsOverride',{'width':390,'height':844,'deviceScaleFactor':1,'mobile':True})
        evaluate("document.querySelector('.case').scrollIntoView({behavior:'instant',block:'start'})")
        time.sleep(.2)
        assert evaluate('document.documentElement.scrollWidth<=innerWidth'),'Mobile horizontal overflow'
        screenshot('mobile-color.png')
        result={'assetLinksChecked':len(parsed.paths),'views':8,'layerSwitches':True,'aoStateFiltering':True,
            'imageDialog':True,'desktopNoHorizontalOverflow':True,'mobileNoHorizontalOverflow':True}
        (screenshots/'checked.json').write_text(json.dumps(result,indent=2))
        print(json.dumps(result,indent=2))
        try:call('Browser.close')
        except Exception:pass
    finally:
        if ws:ws.close()
        try:browser.wait(timeout=10)
        except subprocess.TimeoutExpired:browser.terminate();browser.wait(timeout=10)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report',type=Path);check(parser.parse_args().report)
