"""Playwright checks for playback and result navigation."""
from pathlib import Path
from threading import Thread

import pretty_midi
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
            context = browser.new_context()
            tab = context.new_page()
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
            context.close()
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
    page.wait_for_url('**/results/*')
    play(page, '.original')
    play(page, '.generated')
    assert page.evaluate("contexts.filter(c => c.state === 'running').length") == 1
    page.click('.generated .stop-btn')
    stopped(page)


def test_two_result_tabs(page):
    def rows(tab, deck):
        return tab.locator(deck + ' [name=row]').evaluate_all('xs => xs.map(x => x.value)')

    second = page.context.new_page()
    second.goto(page.url)
    original = rows(page, '.editor')
    second.locator('.length label').get_by_text('8', exact=True).click()
    cases = [(page, '123456', 2), (second, '654321', 1)]
    for tab, seed, _ in cases:
        tab.fill('#bpm', '120')
        tab.fill('[name=seed]', seed)
        tab.click('.generate')
        tab.wait_for_url('**/results/*')
    first_url = page.url
    assert first_url != second.url
    for tab, seed, duration in cases:
        url = tab.url
        for kind in ('original', 'generated'):
            with tab.expect_download() as download:
                tab.click(f'.{kind} a')
            midi = pretty_midi.PrettyMIDI(str(download.value.path()))
            assert midi.get_end_time() == pytest.approx(duration)
        tab.get_by_text('View Execution Logs').click()
        assert seed in tab.locator('.params').inner_text()
        assert tab.get_by_text('View generation history').count() == 4
        tab.get_by_text('Back to results').click()
        assert tab.url == url
    page.get_by_text('Edit Original').click()
    assert rows(page, '.editor') == original
    assert page.locator('[name=seed]').input_value() == '123456'
    page.goto(first_url)
    page.get_by_role('button', name='Generate Again').click()
    page.wait_for_url('**/results/*')
    assert page.url not in (first_url, second.url)
    assert rows(page, '.original') == original
    assert page.context.request.get(first_url).ok


def test_hamming_exact_match_boundaries(page):
    target = page.locator('[name=threshold]')
    hint = page.locator('#hint')
    assert target.get_attribute('aria-describedby') == 'hint'
    assert hint.get_attribute('aria-live') == 'polite'
    for length, boundary in [(8, '0.875'), (16, '0.9375'), (32, '0.96875'), (64, '0.984375')]:
        page.locator('.length label').get_by_text(str(length), exact=True).click()
        target.fill(boundary + '1')
        assert hint.inner_text() == (
            'Only an exact match can reach this target. '
            f'Set target fitness to {boundary} or lower to allow one mismatch per track.')
        assert hint.evaluate('el => getComputedStyle(el).color') == 'rgb(255, 196, 92)'
        assert page.locator('.generate').is_enabled()
        target.fill(boundary)
        assert 'Hamming allows up to 1 mismatched step.' in hint.inner_text()
        assert not page.locator('#hint.exact-warning').count()


def test_directed_swap_exact_match_warning(page):
    target = page.locator('[name=threshold]')
    hint = page.locator('#hint')
    target.fill('0.50001')
    page.click('[name=measure][value=directed_swap] + span')
    assert target.input_value() == '0.50001'
    assert hint.inner_text() == (
        'Only an exact match can reach this target. '
        'Set target fitness to 0.5 or lower to allow a one-step move.')
    assert page.locator('.generate').is_enabled()
    target.fill('0.5')
    assert 'Directed-Swap distance must be at most 1' in hint.inner_text()
    assert not page.locator('#hint.exact-warning').count()
    target.fill('1')
    assert page.locator('#hint.exact-warning').is_visible()
    target.fill('')
    assert hint.inner_text() == 'Enter a fitness from 0 to 1.'
    assert not page.locator('#hint.exact-warning').count()
    target.fill('0.8')
    page.click('[name=measure][value=hamming] + span')
    assert target.input_value() == '0.8'
    assert 'Hamming allows' in hint.inner_text()
    assert not page.locator('#hint.exact-warning').count()


def test_mobile_warning_on_length_change(page):
    page.set_viewport_size({'width': 360, 'height': 800})
    target = page.locator('[name=threshold]')
    target.fill('0.9')
    warning = page.locator('#hint.exact-warning')
    page.locator('.length label').get_by_text('8', exact=True).click()
    assert target.input_value() == '0.9'
    assert warning.is_visible() and '0.875 or lower' in warning.inner_text()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    box = warning.bounding_box()
    assert 0 <= box['x'] and box['x'] + box['width'] <= 360
    assert box['y'] + box['height'] <= page.locator('.generate').bounding_box()['y']
    page.locator('.length label').get_by_text('16', exact=True).click()
    assert not warning.count()
    assert target.input_value() == '0.9'
    assert 'Hamming allows up to 1 mismatched step.' in page.locator('#hint').inner_text()
