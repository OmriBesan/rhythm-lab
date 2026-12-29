"""Playwright audio checks included in normal pytest discovery."""
from pathlib import Path
from threading import Thread

import pytest
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from app import app


@pytest.fixture
def page(tmp_path, monkeypatch):
    monkeypatch.setitem(app.config, 'RUN_DB', tmp_path / 'audio.sqlite3')
    server = make_server('127.0.0.1', 0, app)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as driver:
            bundled = Path(driver.chromium.executable_path).is_file()
            browser = driver.chromium.launch(
                channel='chromium' if bundled else 'chrome',
                ignore_default_args=['--mute-audio', '--autoplay-policy=no-user-gesture-required'],
            )
            tab = browser.new_page()
            tab.set_default_timeout(5000)
            # Fan each output into a real analyser alongside its normal destination.
            # Browser activation, resume and audio scheduling remain unmodified.
            tab.add_init_script("""window.contexts = [];
            const Real = window.AudioContext;
            window.AudioContext=class extends Real {
              constructor(...args) {
                super(...args);
                this.peak=0;
                this.gesture=navigator.userActivation.isActive;
                this.meter=this.createAnalyser();
                const samples=new Float32Array(this.meter.fftSize);
                contexts.push(this);
                const timer=setInterval(()=>{
                  if(this.state==='closed') return clearInterval(timer);
                  this.meter.getFloatTimeDomainData(samples);
                  for (const value of samples) this.peak=Math.max(this.peak, Math.abs(value));
                },15);
              }
            };
            const connect=AudioNode.prototype.connect;
            AudioNode.prototype.connect=function(to,...args) {
              if(to===this.context.destination) connect.call(this,this.context.meter);
              return connect.call(this,to,...args);
            };
            """)
            tab.goto(f'http://127.0.0.1:{server.server_port}/')
            yield tab
            browser.close()
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def play(page, deck='.editor'):
    index = page.evaluate('contexts.length')
    page.click(deck + ' .play-btn')
    page.wait_for_function(
        "i => contexts[i]?.gesture && contexts[i].peak > 0.001", arg=index)
    page.wait_for_selector(deck + ' .playing')


def stopped(page):
    page.wait_for_function("contexts.every(c => c.state === 'closed')")
    assert not page.locator('.playing').count()


def test_legacy_html_and_diagnostics(page):
    page.locator('.track').evaluate_all("rows => rows.forEach(r => delete r.dataset.pitch)")
    play(page)
    page.click('.stop-btn')
    stopped(page)
    messages = []
    page.on('console', lambda msg: messages.append(msg.text))
    kick = page.locator('.track').first
    kick.evaluate("row => row.dataset.pitch = 'invalid'")
    page.click('.play-btn')
    page.wait_for_selector('.audio-error:visible')
    assert any('RangeError' in m and 'Kick' in m and 'audio.js' in m for m in messages)
    kick.evaluate("row => row.dataset.pitch = '36'")
    play(page)
    assert not page.locator('.audio-error:visible').count()


def test_transport_and_result_audio(page):
    play(page)
    page.fill('#bpm', '240')
    stopped(page)
    play(page)
    page.locator('.length label').get_by_text('8', exact=True).click()
    stopped(page)
    play(page)
    page.wait_for_function('contexts.at(-1).currentTime > 0.65')
    assert page.evaluate("contexts.at(-1).state === 'running'")
    page.click('.loop-btn')
    stopped(page)
    play(page)
    stopped(page)
    page.fill('[name=seed]', '42')
    page.click('.generate')
    page.wait_for_url('**/results')
    play(page, '.original')
    play(page, '.generated')
    assert page.evaluate("contexts.filter(c => c.state === 'running').length") == 1
    page.click('.generated .stop-btn')
    stopped(page)
