# RhythmLab

Build a drum groove, evolve a variation and listen to both before exporting them as MIDI. RhythmLab is a Flask demonstration by **Omri Besan**, a Computer Science student at Ariel University, for the **Programming Research Algorithms** course.

![RhythmLab sequencer with four editable drum tracks and genetic algorithm controls](docs/images/homepage.png)

## Try a pattern

1. Toggle hits with a click or focus a pad and press Space. Choose 8, 16, 32 or 64 sixteenth notes. Lengthening a pattern repeats it and shortening keeps the first steps. **Random Rhythm** builds a new input with downbeat kicks, backbeat snares and instrument-specific probabilities.
2. Set the tempo and press **Play**. The browser synthesizes kick, snare, closed hi-hat and crash using Web Audio. Use the loop button to switch between repeating and single-pass playback.
3. Choose a distance measure and press **Generate Variation**. Compare the synchronized grids, listen to either version and download the original or generated MIDI.
4. Open **View Execution Logs** to inspect each track. **Edit Original** restores the input and settings. **Generate Again** uses the same input with a fresh seed.

![Original and generated patterns with added and removed hits and per-track scores](docs/images/results.png)

## How generation works

A track is a binary row where 1 means a hit and 0 means a rest. Each active instrument evolves independently on the same time grid. Silent tracks bypass the search. A kick can never be matched to a snare.

The algorithm starts with random candidates, scores them against the input, selects approximately the top 20% as parents and combines them with single-point crossover. Mutation may replace one step with a random bit, including its current value. The algorithm returns the best candidate seen when it reaches the target fitness or exhausts the generation budget.

| Measure | Fitness | Interpretation |
| --- | --- | --- |
| Hamming | `1 - differing_steps / track_length` | The fraction of steps that agree. A target of 0.9 permits one mismatch in 16 steps. |
| Directed-Swap | `1 / (1 + distance)` | A target of 0.5 permits displacement of at most one step. Anything higher requires an exact match. |

Directed-Swap pairs hits in time order. With unequal hit counts it finds a minimum-cost assignment covering every hit in the shorter list. When one pattern is silent, the cost is the other pattern’s hit count. Two silent patterns have distance zero.

Defaults are 110 BPM, 16 steps, 30 candidates, 20 generations and a mutation probability of 0.3. The app checks binary values, row lengths and preservation of the input. A run may reproduce the input exactly, miss its threshold or change hit density substantially. Neither distance measures musical quality.

### Reproducing a run

Keep the same input rows, settings, Python version and research revision. Enter the **run seed** shown on the results page. Each instrument uses `4 × run seed + track index` in kick, snare, closed hi-hat and crash order (0–3). The seed controls evolution. Random input generation is separate.

Generation 0 is the initial population. The logs use actual candidate scores and generation events from the research implementation. The population mean covers the current generation. The running best can stay steady even when the generation best falls. History values display four decimal places. Comparisons use full precision.

![Expanded generation history showing current best, running best and population mean](docs/images/history.png)

## Research and source

[Target-Based Rhythmic Pattern Generation and Variation with Genetic Algorithms](https://repositori.upf.edu/server/api/core/bitstreams/f98cdd26-cd76-432d-b230-f1998bf1ca7f/content) by Cárthach Ó Nuanáin, Perfecto Herrera and Sergi Jordà (2015).

RhythmLab loads the [research implementation](https://github.com/OmriBesan/pretty-midi/blob/5b9eb3a69f2e35d6b20a8ee01bc8cfee69e6fadd/examples/genetic_rhythm_variation.py) from the `genetic-rhythm-tests` branch of Omri Besan’s fork. Its selection and onset matching draw on [SimpleGA](https://github.com/carthach/SimpleGA). [pretty_midi](https://github.com/craffel/pretty-midi) provides MIDI export.

The separate proposed upstream example on `assignment9-pr` has a smaller interface and lacks the research logging events. It is not the application’s source. This project makes no claim of upstream acceptance. Third-party publication permissions remain under review.

## Local setup

Use Python 3.12, Git and a browser with JavaScript and Web Audio. Run the commands from the RhythmLab repository root. The pinned pip wheel excludes the examples directory, so a **separate checkout at the same revision** supplies the algorithm. The checkout may live anywhere readable. Skip the clone if you already have that exact source.

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
git clone --no-checkout https://github.com/OmriBesan/pretty-midi.git ..\rhythmlab-source
git -C ..\rhythmlab-source checkout --detach 5b9eb3a69f2e35d6b20a8ee01bc8cfee69e6fadd
$env:RHYTHMLAB_ALGORITHM = (Resolve-Path ..\rhythmlab-source\examples\genetic_rhythm_variation.py).Path
.\.venv\Scripts\python.exe -m flask --app app run --host 127.0.0.1 --port 5000
```

### Linux

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
git clone --no-checkout https://github.com/OmriBesan/pretty-midi.git ../rhythmlab-source
git -C ../rhythmlab-source checkout --detach 5b9eb3a69f2e35d6b20a8ee01bc8cfee69e6fadd
export RHYTHMLAB_ALGORITHM="$(realpath ../rhythmlab-source/examples/genetic_rhythm_variation.py)"
.venv/bin/python -m flask --app app run --host 127.0.0.1 --port 5000
```

Open [localhost:5000](http://127.0.0.1:5000/). Stop the development server with Ctrl+C. Set the source variable again in new shells. The loader accepts LF and CRLF, verifies SHA-256 before execution and never downloads code during requests. No existing database is needed.

## Automated tests

The development requirements include pytest and Playwright. Use the same shell and source configuration. Activate the environment with `.\.venv\Scripts\Activate.ps1` on Windows or `source .venv/bin/activate` on Linux, or substitute the virtual environment’s Python executable in the commands below.

```sh
python -m playwright install chromium
python -m pip check
python -m pytest --collect-only
python -m pytest --verbose
```

On Linux, use `python -m playwright install --with-deps chromium` if system libraries are missing. The browser tests can also use installed Google Chrome when the Playwright Chromium executable is absent. Both tests in `tests/test_browser_audio.py` run under normal pytest discovery. They start a temporary local server and measure audio from real clicks. Short percussion sounds may be audible.

## Configuration and deployment

| Variable | Purpose |
| --- | --- |
| `RHYTHMLAB_ALGORITHM` | Path to the pinned Python file. Defaults to `../pretty-midi/examples/genetic_rhythm_variation.py` relative to the project. |
| `RHYTHMLAB_ENV` | Set to `production` for secure cookies and startup checks. |
| `RHYTHMLAB_SECRET` | Private random signing key shared across workers. Production requires at least 32 characters. Without it, local sessions reset on restart. |
| `FLASK_DEBUG` | Set to `0` in production. Never expose the debugger. |

For hosting, install only `requirements.txt`, provision the source before startup and serve `app:app` through a production WSGI server with HTTPS and request rate limits. Provide a private writable instance directory shared by workers on a single host. Keep secrets outside Git.

### Limits

- Tempo is 40–240 BPM, population is 2–50 and generations are 1–40. For 64-step Directed-Swap, population × generations cannot exceed 600. The optional seed ranges from 0 to 2147483647.
- The signed cookie holds a form token and a lookup key. SQLite creates `instance/runs.sqlite3` on first generation. Each result URL identifies one run in the same browser session. Results expire after one hour. Each write removes expired runs and keeps at most the newest 20 per session and 1,000 overall.
- MIDI exports use separate drum tracks at 480 ticks per quarter note. An end marker preserves trailing rests. Some players omit silent tracks or use different drum sounds.
