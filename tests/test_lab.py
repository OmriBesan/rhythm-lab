"""Exercise real research calls, session boundaries, HTML and MIDI exports."""
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import fmean
from threading import Barrier

import pretty_midi
import pytest

from app import DEFAULTS, app, runs
from services.rhythm import (DEFAULT, LENGTHS, MEASURES, TRACKS, ga,
                             load_example, random_pattern)


@pytest.fixture
def client(tmp_path):
    app.config.update(TESTING=True, RUN_DB=tmp_path / 'test.sqlite3')
    with app.test_client() as browser:
        browser.get('/')
        yield browser


def submit(client, **changes):
    with client.session_transaction() as session:
        data = dict(DEFAULTS, token=session['token'], row=DEFAULT)
    data.update(seed=42)
    data.update(changes)
    return client.post('/generate', data=data)


def read_run(client, url):
    with client.session_transaction() as session:
        return runs.read(app.config['RUN_DB'], session['run_key'], url.rsplit('/', 1)[1])


def test_pages(client):
    home = client.get('/')
    assert b'Genetic Rhythm Variation Generator' in home.data
    assert b'repositori.upf.edu' in home.data
    assert b'/static/favicon.svg' in home.data
    for path in ('/static/favicon.svg', '/favicon.ico'):
        response = client.get(path)
        assert response.status_code == 200 and response.mimetype == 'image/svg+xml'
        response.close()
    assert b'Omri Besan' in client.get('/about').data
    assert b'Ariel University' in client.get('/about').data


@pytest.mark.parametrize('changes', [
    dict(row=['x' * 16] + DEFAULT[1:]), dict(row=DEFAULT[:-1]),
    dict(row=['1'] + DEFAULT[1:]), dict(length=12), dict(length=128),
    dict(measure='unknown'), dict(bpm=39), dict(bpm=241),
    dict(population=1), dict(population=51), dict(generations='3.5'),
    dict(generations=41), dict(threshold='nan'), dict(mutation=-.01),
    dict(seed=2**31), dict(seed='oops'),
    dict(length=64, row=['1' * 64] * 4, measure='directed_swap',
         population=40, generations=20),
])
def test_reject_invalid(client, changes):
    assert submit(client, **changes).status_code == 400
    assert not app.config['RUN_DB'].exists()


@pytest.mark.parametrize('length', LENGTHS)
@pytest.mark.parametrize('measure', MEASURES)
def test_random_generation(client, length, measure):
    rows = client.get(f'/random?length={length}').json['rows']
    assert len(rows) == 4 and rows[0][0] == rows[1][4] == '1'
    assert all(len(r) == length and set(r) <= {'0', '1'} for r in rows)
    response = submit(client, row=rows, length=length, measure=measure)
    assert response.status_code == 303 and response.location.startswith('/results/')
    url = response.location
    run = read_run(client, url)
    assert len({t['seed'] for t in run['tracks']}) == 4
    for row, t in zip(rows, run['tracks'], strict=True):
        assert t['original'] == row
        assert len(t['generated']) == length
        assert set(t['generated']) <= {'0', '1'}
        a, b = list(map(int, row)), list(map(int, t['generated']))
        assert t['swap'] == ga.directed_swap_distance(a, b)
        assert t['hamming'] == ga.hamming_distance(a, b)
        assert t['ms'] >= 0
        if any(a):
            assert 0 <= t['generations'] <= DEFAULTS['generations']
            assert (t['fitness'] >= .9) == (t['stop'] == 'Threshold reached')
            assert t['fitness'] >= t['initial']
    assert b'Pattern analysis' in client.get(url).data
    assert b'Track processing' in client.get(url + '/logs').data


@pytest.mark.parametrize('measure', MEASURES)
def test_seed_and_edit(client, measure):
    rows = random_pattern(16, 30)
    outputs = []
    for _ in range(2):
        url = submit(client, measure=measure, seed=123, row=rows).location
        outputs.append([t['generated'] for t in read_run(client, url)['tracks']])
    assert outputs[0] == outputs[1]
    html = client.get('/?edit=' + url.split('/')[-1]).get_data(as_text=True)
    assert all(row in html for row in rows)
    with client.session_transaction() as session:
        token = session['token']
    response = client.post(url + '/again', data={'token': token})
    assert response.status_code == 303
    url = response.location
    assert [t['original'] for t in read_run(client, url)['tracks']] == rows


def test_log_isolation(client):
    url = submit(client, seed=123456).location
    other = app.test_client()
    other.get('/')
    second = submit(other, seed=654321).location
    for path in [url, url + '/logs', url + '/midi/original', url + '/midi/generated',
                 '/?edit=' + url.split('/')[-1]]:
        assert other.get(path).status_code == 404
    with other.session_transaction() as session:
        token = session['token']
    assert other.post(url + '/again', data={'token': token}).status_code == 404
    assert b'123456' in client.get(url + '/logs').data
    assert b'123456' not in other.get(second + '/logs').data
    assert b'654321' not in client.get(url + '/logs').data
    assert client.post(url + '/again', data={'token': 'invalid'}).status_code == 400
    assert client.get('/random?length=100000').status_code == 400


@pytest.mark.parametrize('kind', ['original', 'generated'])
def test_download_tracks(client, kind):
    rows = ['10001000', '00100000', '10101010', '01000000']
    url = submit(client, row=rows, length=8, bpm=120).location
    response = client.get(url + '/midi/' + kind)
    assert response.mimetype == 'audio/midi'
    midi = pretty_midi.PrettyMIDI(BytesIO(response.data))
    assert midi.get_tempo_changes()[1][0] == pytest.approx(120)
    assert midi.get_end_time() == pytest.approx(1)
    expected = {}
    for (name, pitch), track in zip(TRACKS, read_run(client, url)['tracks']):
        if '1' in track[kind]:
            expected[name] = [(pitch, i / 8, (i + 1) / 8)
                              for i, bit in enumerate(track[kind]) if bit == '1']
    assert {drum.name for drum in midi.instruments} == set(expected)
    for drum in midi.instruments:
        assert drum.is_drum
        assert [(n.pitch, n.start, n.end) for n in drum.notes] == expected[drum.name]


def test_silence_and_trailing_rests(client):
    url = submit(client, row=['0' * 16] * 4, bpm=120).location
    assert b'Exact match' in client.get(url).data
    assert b'Silent track preserved' in client.get(url + '/logs').data
    midi = pretty_midi.PrettyMIDI(BytesIO(client.get(url + '/midi/generated').data))
    assert not any(i.notes for i in midi.instruments)
    assert midi.get_end_time() == pytest.approx(2)


def test_reject_different_algorithm(tmp_path, monkeypatch):
    file = tmp_path / 'unexpected.py'
    file.write_text('raise AssertionError()')
    monkeypatch.setenv('RHYTHMLAB_ALGORITHM', str(file))
    with pytest.raises(RuntimeError, match='research example'):
        load_example()


@pytest.mark.parametrize('measure', MEASURES)
def test_history_from_single_call(client, monkeypatch, measure):
    # Observe the scores during one search without constructing another population.
    scores = []
    name = 'rhythm_fitness' if measure == 'hamming' else 'directed_swap_fitness'
    fitness = getattr(ga, name)

    def record(*args):
        value = fitness(*args)
        scores.append(value)
        return value

    monkeypatch.setattr(ga, name, record)
    response = submit(client, row=[DEFAULT[0]] + ['0' * 16] * 3, population=4, generations=6,
                      threshold=1, mutation=1, measure=measure)
    url = response.location
    run = read_run(client, url)
    track = run['tracks'][0]
    assert len(track['history']) == track['generations'] + 1
    for i, event in enumerate(track['history']):
        population = scores[i * 4:(i + 1) * 4]
        assert event == dict(generation=i, best=max(population),
                             running=max(scores[:(i + 1) * 4]), average=fmean(population))
    assert track['fitness'] == track['history'][-1]['running']
    assert all(not t['history'] for t in run['tracks'][1:])
    count = len(scores)
    assert count == 4 * len(track['history']) + 4  # One final validation per track
    html = client.get(url + '/logs').get_data(as_text=True)
    assert html.count('View generation history') == 4
    for field in ('best', 'running', 'average'):
        value = track['history'][0][field]
        assert f'<td title="{value}">{value:.4f}</td>' in html
    assert len(scores) == count


def test_cookie_and_expiry(client, monkeypatch):
    response = submit(client, row=random_pattern(64, 82), seed=2147483647,
                      length=64, population=2, generations=40,
                      threshold=1, measure='directed_swap')
    url = response.location
    assert len(client.get_cookie(app.config['SESSION_COOKIE_NAME']).value) < 512
    assert sum(len(t['history']) for t in read_run(client, url)['tracks']) == 164
    with client.session_transaction() as session:
        assert set(session) == {'token', 'run_key'}
    monkeypatch.setattr(runs, 'LIFETIME', -1)
    expired = submit(client, threshold=0).location
    for path in [expired, expired + '/logs', '/results/unknown']:
        response = client.get(path)
        assert response.status_code == 404
        assert b'expire after one hour' in response.data
    assert client.get(url).status_code == 200


def test_retention(client, monkeypatch):
    monkeypatch.setattr(runs, 'PER_SESSION', 2)
    monkeypatch.setattr(runs, 'MAX_RUNS', 3)
    other = app.test_client()
    other.get('/')
    first = submit(other, threshold=0).location
    urls = [submit(client, threshold=0).location for _ in range(3)]
    assert client.get(urls[0]).status_code == 404
    assert other.get(first).status_code == 200
    newest = submit(other, threshold=0).location
    assert other.get(first).status_code == 404
    assert other.get(newest).status_code == 200
    assert all(client.get(path).status_code == 200 for path in urls[1:])


def test_concurrent_runs(client, monkeypatch):
    barrier = Barrier(2)
    original = ga.generate_rhythm_variation

    def overlap(*args, **kwargs):
        barrier.wait(timeout=5)
        return original(*args, **kwargs)

    monkeypatch.setattr(ga, 'generate_rhythm_variation', overlap)

    def run(seed):
        browser = app.test_client()
        browser.get('/')
        response = submit(browser, seed=seed, generations=3, population=seed,
                          threshold=0 if seed == 5 else 1)
        return read_run(browser, response.location)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(run, [5, 9])
    for seed, data in [(5, first), (9, second)]:
        assert data['seed'] == seed
        for i, track in enumerate(data['tracks']):
            assert track['seed'] == seed * 4 + i
            assert len(track['history']) == (1 if seed == 5 else 4)


def test_source_line_endings(monkeypatch, tmp_path):
    source = Path(ga.generate_rhythm_variation.__code__.co_filename).read_bytes()
    path = tmp_path / 'verified.py'
    monkeypatch.setenv('RHYTHMLAB_ALGORITHM', str(path))
    for newline in (b'\n', b'\r\n'):
        path.write_bytes(source.replace(b'\r\n', b'\n').replace(b'\n', newline))
        assert load_example().hamming_distance([1], [0]) == 1


@pytest.mark.parametrize('bpm', [40, 110, 240])
def test_midi_grid_with_simultaneous_hits(client, bpm):
    url = submit(client, bpm=bpm, row=['11001000'] * 4, length=8, threshold=0).location
    midi = pretty_midi.PrettyMIDI(BytesIO(client.get(url + '/midi/original').data))
    step = 15 / bpm
    assert midi.get_end_time() == pytest.approx(8 * step, abs=2e-6)
    assert len(midi.instruments) == 4
    for drum, (_, pitch) in zip(midi.instruments, TRACKS):
        assert [n.pitch for n in drum.notes] == [pitch] * 3
        assert [n.start for n in drum.notes] == pytest.approx([0, step, step * 4], abs=1e-6)
        assert [n.end for n in drum.notes] == pytest.approx([step, 2*step, 5*step], abs=2e-6)
