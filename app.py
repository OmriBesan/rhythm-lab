"""RhythmLab — local Flask demonstration."""
import os
import secrets
from pathlib import Path

from flask import (Flask, abort, redirect, render_template, request,
                   send_file, session, url_for)

from services import runs
from services.rhythm import (DEFAULT, LENGTHS, MEASURES, TRACKS, generate,
                             midi_file, random_pattern)

app = Flask(__name__)
production = os.getenv('RHYTHMLAB_ENV') == 'production'
secret = os.getenv('RHYTHMLAB_SECRET')
if production and (not secret or len(secret) < 32 or app.debug):
    raise RuntimeError('Production requires debug off and a strong RHYTHMLAB_SECRET (32+ characters).')
app.config.update(SECRET_KEY=secret or secrets.token_bytes(32),
                  TEMPLATES_AUTO_RELOAD=not production,
                  RUN_DB=Path(app.instance_path) / 'runs.sqlite3',
                  SESSION_COOKIE_SECURE=production,
                  MAX_CONTENT_LENGTH=8192, SESSION_COOKIE_SAMESITE='Lax',
                  SESSION_COOKIE_NAME='rhythmlab_session',
                  SESSION_COOKIE_HTTPONLY=True)
app.jinja_env.globals.update(instruments=TRACKS, lengths=LENGTHS, measures=MEASURES)
DEFAULTS = dict(bpm=110, length=16, population=30, generations=20, mutation=.3,
                threshold=.9, seed=None, measure='hamming')


@app.before_request
def check_post():
    if request.method == 'POST' and (
        not session.get('token') or request.form.get('token') != session['token']
    ):
        abort(400, 'Session expired. Return to the generator and try again.')


@app.after_request
def privacy(response):
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    return response


def validate(form):
    def number(name, low, high, kind=int):
        try:
            value = kind(form.get(name, ''))
            if low <= value <= high:
                return value
        except (ValueError, OverflowError):
            pass
        raise ValueError(f'Enter {name} between {low} and {high}.')

    length = number('length', 8, 64)
    rows = form.getlist('row')
    if length not in LENGTHS:
        raise ValueError('Choose 8, 16, 32 or 64 steps.')
    if len(rows) != 4 or any(len(row) != length or set(row) - set('01') for row in rows):
        raise ValueError('Provide four binary rows matching the selected length.')
    if form.get('measure') not in MEASURES:
        raise ValueError('Choose Hamming or Directed-Swap.')
    settings = dict(length=length, bpm=number('bpm', 40, 240),
                    population=number('population', 2, 50),
                    generations=number('generations', 1, 40),
                    mutation=number('mutation', 0, 1, float),
                    threshold=number('threshold', 0, 1, float),
                    measure=form['measure'],
                    seed=number('seed', 0, 2**31-1) if form.get('seed') else None)
    if (settings['measure'] == 'directed_swap' and length == 64
            and settings['population'] * settings['generations'] > 600):
        raise ValueError('For 64-step Directed-Swap, keep population × generations at 600 or less.')
    return rows, settings


@app.get('/favicon.ico')
def favicon():
    return app.send_static_file('favicon.svg')


@app.get('/')
def home():
    session.setdefault('token', secrets.token_hex(16))
    session.setdefault('run_key', secrets.token_hex(32))
    last = get_result(request.args['edit']) if 'edit' in request.args else None
    return render_template('index.html', settings=last['settings'] if last else DEFAULTS,
                           rows=[t['original'] for t in last['tracks']] if last else DEFAULT)


@app.get('/random')
def randomize():
    try:
        return {'rows': random_pattern(request.args.get('length', type=int))}
    except ValueError as exc:
        abort(400, str(exc))


@app.post('/generate')
def run():
    try:
        rows, settings = validate(request.form)
    except ValueError as exc:
        abort(400, str(exc))
    return store_result(generate(rows, settings))


def store_result(result):
    owner = session.setdefault('run_key', secrets.token_hex(32))
    run_id = runs.save(app.config['RUN_DB'], owner, result)
    return redirect(url_for('results', run_id=run_id), code=303)


def get_result(run_id):
    result = runs.read(app.config['RUN_DB'], session.get('run_key'), run_id)
    if result is None:
        abort(404, 'Result unavailable in this session. Results expire after one hour '
              'and older runs may be removed sooner. Generate a new variation.')
    return result


@app.post('/results/<run_id>/again')
def again(run_id):
    last = get_result(run_id)
    settings = dict(last['settings'], seed=None)
    return store_result(generate([t['original'] for t in last['tracks']], settings))


@app.get('/results/<run_id>')
def results(run_id):
    data = get_result(run_id)
    rows = data['tracks']
    totals = {key: sum(t[key] for t in rows)
              for key in ('ms', 'hits', 'out', 'hamming', 'swap', 'added', 'fitness')}
    active = [t for t in rows if t['hits']]
    reached = sum(t['fitness'] >= data['settings']['threshold'] for t in active)
    return render_template('results.html', run_id=run_id, **data, totals=totals,
                           active=len(active), reached=reached)


@app.get('/results/<run_id>/logs')
def logs(run_id):
    return render_template('logs.html', run_id=run_id, **get_result(run_id))


@app.get('/results/<run_id>/midi/<kind>')
def midi(run_id, kind):
    if kind not in ('original', 'generated'):
        abort(404)
    data = get_result(run_id)
    return send_file(midi_file([t[kind] for t in data['tracks']], data['settings']['bpm']),
                     mimetype='audio/midi', download_name=f'rhythmlab-{kind}.mid',
                     as_attachment=True)


@app.get('/about')
def about():
    return render_template('about.html')


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(413)
def problem(error):
    return render_template('error.html', message=error.description), error.code


if __name__ == '__main__':
    app.run()
