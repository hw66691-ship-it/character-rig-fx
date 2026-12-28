'use strict';

const english = new URLSearchParams(location.search).get('lang') === 'en';
const language = document.getElementById('lang');
if (english) {
  document.documentElement.lang = 'en';
  document.title = 'Character Rig FX · Interactive demos';
  language.lang = language.hreflang = 'zh-Hans';
  language.textContent = '中文';
  language.setAttribute('aria-label', '简体中文');
  language.href = '?lang=zh';
  document.querySelectorAll('[data-en]').forEach(element => {
    element.textContent = element.dataset.en;
  });
}
const still = document.getElementById('still');
const buttons = document.querySelectorAll('#compare button');
for (const button of buttons) {
  button.addEventListener('click', () => {
    still.src = 'docs/media/' + button.dataset.img + '.jpg';
    still.alt = 'Aster · ' + button.textContent;
    for (const other of buttons) {
      other.setAttribute('aria-pressed', String(button === other));
    }
  });
}

const play = document.getElementById('play');
const motion = document.getElementById('motion');
const preference = matchMedia('(prefers-reduced-motion: reduce)');
function animate(on) {
  motion.src = 'docs/media/ember.' + (on ? 'gif' : 'jpg');
  play.setAttribute('aria-pressed', String(on));
  play.textContent = on ? (english ? 'Show still' : '查看静帧') : (english ? 'Play clip' : '播放动图');
}
play.addEventListener('click', () => animate(play.getAttribute('aria-pressed') !== 'true'));
preference.addEventListener('change', event => animate(!event.matches));
animate(!preference.matches);
document.documentElement.classList.add('js');
