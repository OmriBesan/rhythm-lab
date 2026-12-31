import {play, stop} from './audio.js?v=2';

const form = document.querySelector('#editor');
const bpm = document.querySelector('#bpm');

function render(deck) {
  const editable = deck.dataset.kind === 'editor';
  const length = deck.querySelector('[name=row]').value.length;
  deck.querySelector('.grid').style.setProperty('--steps', length);
  deck.querySelectorAll('.line').forEach(line => {
    const cells = line.querySelector('.cells');
    const input = line.querySelector('input');
    const original = line.dataset.original;
    cells.replaceChildren();
    for (let i = 0; i < length; i++) {
      const el = document.createElement(input && editable ? 'button' : 'span');
      el.dataset.step = i;
      if (i % 4 === 0 && i) el.classList.add('beat');
      if (!input) {
        el.textContent = i + 1;
      } else {
        const label = line.dataset.name + ', step ' + (i + 1);
        const on = input.value[i] === '1';
        el.classList.toggle('on', on);
        if (editable) {
          el.type = 'button';
          el.setAttribute('aria-label', label);
          el.ariaPressed = String(on);
          el.onclick = () => {
            const value = el.classList.toggle('on');
            input.value = input.value.slice(0, i) + Number(value) + input.value.slice(i + 1);
            el.ariaPressed = String(value);
          };
        } else {
          const changed = original && original[i] !== input.value[i];
          const state = changed ? (on ? 'added' : 'removed') : (on ? 'hit' : 'rest');
          el.setAttribute('role', 'img');
          el.setAttribute('aria-label', label + ', ' + state);
          el.title = label + ', ' + state;
          if (changed) {
            el.classList.add(state);
            el.textContent = on ? '+' : '−';
          }
        }
      }
      cells.append(el);
    }
  });
}

for (const deck of document.querySelectorAll('.deck')) {
  render(deck);
  const scroll = deck.querySelector('.scroll');
  function showScrollHint() {
    deck.querySelector('.scroll-note').hidden = scroll.scrollWidth <= scroll.clientWidth;
  }
  new ResizeObserver(showScrollHint).observe(scroll);
  new ResizeObserver(showScrollHint).observe(deck.querySelector('.ruler'));
  const rows = Array.from(deck.querySelectorAll('[name=row]'));
  const message = document.createElement('p');
  message.setAttribute('role', 'alert');
  message.className = 'audio-error';
  message.hidden = true;
  deck.querySelector('.toolbar').after(message);
  deck.querySelector('.play-btn').onclick = () => {
    message.hidden = true;
    if (bpm && !bpm.reportValidity()) return;
    play(deck, rows, Number(bpm?.value || deck.dataset.bpm), error => {
      message.textContent = 'Playback failed (' + error.name + '): ' + error.message;
      message.hidden = false;
    });
  };
  deck.querySelector('.stop-btn').onclick = stop;
  const loop = deck.querySelector('.loop-btn');
  loop.onclick = () => {
    loop.setAttribute('aria-pressed', String(loop.getAttribute('aria-pressed') !== 'true'));
  };
}

const grids = document.querySelectorAll('.deck:not(.editor) .scroll');
for (const grid of grids) {
  grid.addEventListener('scroll', () => {
    for (const other of grids) {
      if (other.scrollLeft !== grid.scrollLeft) other.scrollLeft = grid.scrollLeft;
    }
  });
}

function thresholdHint(swap, length, threshold) {
  if (!(threshold >= 0 && threshold <= 1)) return {text: 'Enter a fitness from 0 to 1.'};
  // Compare the actual score at each integer boundary, avoiding inverse rounding.
  const limit = swap ? length * (length - 1) : length;
  const score = d => swap ? 1 / (1 + d) : 1 - d / length;
  const boundary = score(1);
  if (threshold > boundary) {
    const change = swap ? 'a one-step move' : 'one mismatch per track';
    return {
      warning: true,
      text: 'Only an exact match can reach this target. ' +
        `Set target fitness to ${boundary} or lower to allow ${change}.`
    };
  }
  let distance = 1;
  while (distance < limit && score(distance + 1) >= threshold) distance++;
  const prefix = length + ' steps per track: ';
  if (distance === limit) return {text: prefix + 'any initial score reaches this target.'};
  if (swap) {
    return {text: prefix + 'Directed-Swap distance must be at most ' + distance + ' to reach the target.'};
  }
  return {text: prefix + 'Hamming allows up to ' + distance + ' mismatched ' +
    (distance === 1 ? 'step.' : 'steps.')};
}

if (form) {
  const deck = form.querySelector('.deck');
  const fields = form.elements;
  const lengthOptions = fields.namedItem('length');
  const rows = Array.from(form.querySelectorAll('[name=row]'));
  const notice = document.querySelector('#notice');
  function setRows(pattern) {
    stop();
    rows.forEach((row, i) => { row.value = pattern[i]; });
    render(deck);
    deck.querySelector('.scroll').scrollLeft = 0;
  }
  const hint = document.querySelector('#hint');
  function settings() {
    const swap = fields.measure.value === 'directed_swap';
    const {text, warning = false} = thresholdHint(swap, Number(lengthOptions.value), fields.threshold.valueAsNumber);
    hint.classList.toggle('exact-warning', warning);
    if (hint.textContent !== text) hint.textContent = text;
    const over = swap && lengthOptions.value === '64' &&
      Number(fields.population.value) * Number(fields.generations.value) > 600;
    notice.textContent = over ? 'For 64-step Directed-Swap, keep population × generations at 600 or less.' : '';
    form.querySelector('.generate').disabled = over;
  }
  form.addEventListener('input', settings);
  form.querySelectorAll('[name=length]').forEach(el => {
    el.onchange = () => {
      const n = Number(el.value);
      setRows(rows.map(row => row.value.repeat(Math.ceil(n / row.value.length)).slice(0, n)));
    };
  });
  bpm.oninput = stop;
  form.querySelectorAll('[data-delta]').forEach(button => {
    button.onclick = () => {
      stop();
      bpm.value = Math.max(40, Math.min(240, Number(bpm.value) + Number(button.dataset.delta)));
    };
  });
  document.querySelector('#clear').onclick = () => setRows(rows.map(row => '0'.repeat(row.value.length)));
  const random = document.querySelector('#random');
  random.onclick = async () => {
    const length = lengthOptions.value;
    random.disabled = true;
    try {
      const response = await fetch(random.dataset.url + '?length=' + length);
      if (!response.ok) throw Error();
      const data = await response.json();
      if (length === lengthOptions.value) setRows(data.rows);
    } catch {
      notice.textContent = 'Could not load a rhythm. Please retry.';
    } finally {
      random.disabled = false;
    }
  };
  settings();
}
document.addEventListener('submit', event => {
  stop();
  const submit = event.submitter;
  if (submit) {
    submit.disabled = true;
    submit.textContent = 'Generating…';
  }
});
window.addEventListener('pageshow', e => {
  if (e.persisted) location.reload();
});
