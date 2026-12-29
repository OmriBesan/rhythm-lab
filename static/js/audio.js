// All voices are synthesized locally. The audio clock also drives the playhead.
let active;

// A running Flask process may still render pre-pitch templates. Only use
// the known drum names when that attribute is absent, never an array index.
const legacyPitches = new Map([
  ['Kick', 36], ['Snare', 38], ['Closed Hi-Hat', 42], ['Crash', 49],
]);

function pitchFor(row) {
  const {pitch, name} = row.closest('.track').dataset;
  const value = pitch === undefined ? legacyPitches.get(name) : Number(pitch);
  if (![36, 38, 42, 49].includes(value)) {
    throw new RangeError('Missing or unsupported drum pitch for ' + name);
  }
  return value;
}

function logError(error) {
  console.error('[RhythmLab audio]', error.name, error.message, error.stack);
}

function hit(ctx, noise, pitch, at) {
  function envelope(source, level, duration, filter) {
    const gain = ctx.createGain();
    gain.gain.setValueAtTime(level, at);
    gain.gain.exponentialRampToValueAtTime(0.0001, at + duration);
    if (filter) source.connect(filter).connect(gain);
    else source.connect(gain);
    gain.connect(ctx.destination);
    source.start(at);
    source.stop(at + duration);
  }
  if (pitch === 36 || pitch === 38) {
    const kick = pitch === 36;
    const osc = ctx.createOscillator();
    osc.frequency.setValueAtTime(kick ? 155 : 230, at);
    osc.frequency.exponentialRampToValueAtTime(kick ? 46 : 154, at + 0.07);
    envelope(osc, kick ? 0.55 : 0.19, kick ? 0.38 : 0.16);
    if (kick) return;
  }
  const source = ctx.createBufferSource();
  source.buffer = noise;
  const filter = ctx.createBiquadFilter();
  filter.type = pitch === 38 ? 'bandpass' : 'highpass';
  filter.frequency.value = {38: 2100, 42: 7200, 49: 4200}[pitch];
  envelope(source, {38: 0.49, 42: 0.23, 49: 0.22}[pitch],
    {38: 0.25, 42: 0.075, 49: 1.35}[pitch], filter);
  if (pitch === 49) {
    for (const freq of [3371, 5129, 6277, 7981]) {
      const metal = ctx.createOscillator();
      metal.frequency.value = freq;
      envelope(metal, 0.021, 0.65);
    }
  }
}

export function stop() {
  if (!active) return;
  const {ctx, timer, frame, deck} = active;
  active = null;
  clearInterval(timer);
  cancelAnimationFrame(frame);
  if (ctx.state !== 'closed') ctx.close().catch(logError);
  deck.querySelectorAll('.playing').forEach(el => el.classList.remove('playing'));
  deck.querySelector('.play-btn').classList.remove('running');
}

export async function play(deck, rows, bpm, onError) {
  stop();
  let session;
  function fail(error) {
    logError(error);
    if (session && session !== active) return;
    stop();
    onError(error);
  }
  try {
    const pitches = rows.map(pitchFor);
    if (!Number.isFinite(bpm) || bpm <= 0) throw new RangeError('Invalid tempo');
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) throw new Error('Web Audio is unavailable in this browser.');
    // Create and resume during the click, before yielding to any other task.
    const ctx = new Context();
    session = {ctx, deck};
    active = session;
    await ctx.resume();
    if (session !== active) return;
    start(session, rows, pitches, bpm, fail);
  } catch (error) {
    fail(error);
  }
}

function start(session, rows, pitches, bpm, fail) {
  const {ctx, deck} = session;
  function guarded(callback) {
    return () => {
      if (session !== active) return;
      try {
        callback();
      } catch (error) {
        fail(error);
      }
    };
  }
  deck.querySelector('.play-btn').classList.add('running');
  const noise = ctx.createBuffer(1, Math.ceil(ctx.sampleRate * 1.4), ctx.sampleRate);
  const data = noise.getChannelData(0);
  for (let i = 0; i < data.length; i++) data[i] = Math.random() * 2 - 1;
  const length = rows[0].value.length;
  const dt = 60 / bpm / 4;
  const start = ctx.currentTime + 0.05;
  let next = 0, done = false, previous = -1;
  function schedule() {
    // Skip missed events if the tab was suspended.
    next = Math.max(next, Math.floor((ctx.currentTime - start) / dt));
    while (!done && start + next * dt < ctx.currentTime + 0.1) {
      if (next > 0 && next % length === 0 &&
          deck.querySelector('.loop-btn').getAttribute('aria-pressed') !== 'true') {
        done = true;
        break;
      }
      rows.forEach((row, index) => {
        if (row.value[next % length] === '1') hit(ctx, noise, pitches[index], start + next * dt);
      });
      next++;
    }
  }
  function draw() {
    const now = ctx.getOutputTimestamp?.().contextTime || ctx.currentTime;
    const tick = Math.floor((now - start) / dt);
    if (done && tick >= next) return stop();
    const index = tick % length;
    if (tick >= 0 && index !== previous) {
      deck.querySelectorAll('.playing').forEach(el => el.classList.remove('playing'));
      const column = deck.querySelectorAll('[data-step="' + index + '"]');
      column.forEach(el => el.classList.add('playing'));
      const scroll = deck.querySelector('.scroll');
      const pos = column[0].getBoundingClientRect();
      const bounds = scroll.getBoundingClientRect();
      const left = deck.querySelector('.label').offsetWidth;
      if (pos.right > bounds.right || pos.left < bounds.left + left - 1)
        scroll.scrollLeft += pos.left - bounds.left - left;
      previous = index;
    }
    session.frame = requestAnimationFrame(nextFrame);
  }
  const nextFrame = guarded(draw);
  schedule();
  session.timer = setInterval(guarded(schedule), 25);
  draw();
}
window.addEventListener('pagehide', stop);
document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); });
