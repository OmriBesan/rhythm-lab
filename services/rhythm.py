"""Load the pinned research example and run it on separate drum tracks."""
import hashlib
import io
import logging
from statistics import fmean
import os
import random
import secrets
import time
from contextvars import ContextVar
from pathlib import Path
from types import ModuleType

import pretty_midi

TRACKS = [('Kick', 36), ('Snare', 38), ('Closed Hi-Hat', 42), ('Crash', 49)]
LENGTHS = (8, 16, 32, 64)
MEASURES = {'hamming': 'Hamming', 'directed_swap': 'Directed-Swap'}
DEFAULT = ['1000001010010000', '0000100000001000',
           '1010101010111010', '1000000000000000']
REVISION = '5b9eb3a69f2e35d6b20a8ee01bc8cfee69e6fadd'
DIGEST = '9c6f373204e7da2422cceb14d2c329c1171124c08c2ea92414d1d068b5531cda'
current_track = ContextVar('current_track', default=None)


class Progress(logging.Handler):
    """Collect raw scores from this request, before log message rounding."""

    def emit(self, record):
        track = current_track.get()
        if track is None:
            return
        if record.msg.startswith(('rhythm_fitness result:', 'directed_swap_fitness result:')):
            track['scores'].append(record.args[0])
        elif record.msg.startswith(('Generation 0 (initial):', 'Generation %d: best_fitness=')):
            generation = 0 if len(record.args) == 1 else record.args[0]
            best = record.args[-1]
            history = track['history']
            scores = track['scores']
            if (generation != len(history) or len(scores) != track['population']
                    or max(scores) != best):
                raise RuntimeError('Unexpected generation events')
            running = max(best, history[-1]['running']) if history else best
            history.append(dict(generation=generation, best=best,
                                running=running, average=fmean(scores)))
            scores.clear()
            track['initial'] = history[0]['best']
            track['generations'] = generation
        elif record.msg.startswith('Early stop'):
            track['stop'] = 'Threshold reached'
        elif record.msg.startswith('generate_rhythm_variation finished'):
            track['stop'] = 'Generation limit reached'


def load_example():
    default = Path(__file__).resolve().parents[2] / 'pretty-midi/examples/genetic_rhythm_variation.py'
    path = Path(os.getenv('RHYTHMLAB_ALGORITHM', default)).resolve()
    try:
        source = path.read_bytes().replace(b'\r\n', b'\n')
    except OSError:
        raise RuntimeError(
            'Set RHYTHMLAB_ALGORITHM to the readable genetic_rhythm_variation.py '
            'from pretty-midi revision ' + REVISION
        ) from None
    if hashlib.sha256(source).hexdigest() != DIGEST:
        raise RuntimeError('Expected the research example from ' + REVISION)
    # Execute exactly the verified bytes. Do not write into the source checkout.
    module = ModuleType('rhythmlab_research')
    exec(compile(source, str(path), 'exec'), module.__dict__)
    module.logger.handlers = [Progress()]
    module.logger.setLevel(logging.DEBUG)
    module.logger.propagate = False
    return module


ga = load_example()


def random_pattern(length, seed=None):
    if length not in LENGTHS:
        raise ValueError('Choose 8, 16, 32 or 64 steps.')
    rng = random.Random(seed)
    rows = ['', '', '', '']
    for i in range(length):
        beat = i % 4 == 0
        probabilities = (
            1 if i % 16 == 0 else .73 if i % 8 == 0 else .18,
            1 if i % 8 == 4 else .06,
            .95 if i % 2 == 0 else .17,
            .76 if i % 16 == 0 else .04 if beat else 0,
        )
        for j, chance in enumerate(probabilities):
            rows[j] += '1' if rng.random() < chance else '0'
    return rows


def generate(pattern, settings):
    seed = settings['seed']
    if seed is None:
        seed = secrets.randbelow(2**31)
    tracks = []
    for index, bits in enumerate(pattern):
        source = list(map(int, bits))
        track = dict(seed=seed * len(TRACKS) + index, history=[],
                     scores=[], population=settings['population'])
        before = source[:]
        token = current_track.set(track)
        try:
            start = time.perf_counter()
            if any(source):
                result = ga.generate_rhythm_variation(
                    source, population_size=settings['population'],
                    target_fitness=settings['threshold'],
                    mutation_rate=settings['mutation'],
                    generations=settings['generations'], random_seed=track['seed'],
                    distance_measure=settings['measure'])
            else:
                result = source[:]
                track.update(stop='Silent track preserved', generations=0)
            track['ms'] = (time.perf_counter() - start) * 1000
        finally:
            current_track.reset(token)
        del track['scores'], track['population']
        if source != before or len(result) != len(bits) or not set(result) <= {0, 1}:
            raise RuntimeError('Invalid rhythm output')
        score = (ga.rhythm_fitness if settings['measure'] == 'hamming'
                 else ga.directed_swap_fitness)
        track.update(original=bits, generated=''.join(map(str, result)),
                     hamming=ga.hamming_distance(source, result),
                     swap=ga.directed_swap_distance(source, result),
                     fitness=score(source, result), hits=sum(source), out=sum(result),
                     added=sum(a < b for a, b in zip(source, result)))
        if track['hits'] and (not track['history'] or 'stop' not in track
                              or track['history'][-1]['running'] != track['fitness']):
            raise RuntimeError('Incomplete generation history')
        tracks.append(track)
    return {'tracks': tracks, 'settings': settings, 'seed': seed}


def midi_file(rows, bpm):
    midi = pretty_midi.PrettyMIDI(initial_tempo=bpm, resolution=480)
    step = 60 / bpm / 4
    for (name, pitch), row in zip(TRACKS, rows):
        drum = pretty_midi.Instrument(program=0, is_drum=True, name=name)
        for i, bit in enumerate(row):
            if bit == '1':
                drum.notes.append(pretty_midi.Note(100, pitch, i * step, (i + 1) * step))
        midi.instruments.append(drum)
    # Keep trailing rests without inventing a final note.
    midi.text_events.append(pretty_midi.Text('Pattern end', len(rows[0]) * step))
    output = io.BytesIO()
    midi.write(output)
    output.seek(0)
    return output
