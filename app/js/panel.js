// Detail panel (side column on desktop, bottom sheet on phones).
// Every scraped string goes in through textContent / attribute setters.

import { loadDetail, loadPeople } from './data.js';
import { genreColor } from './graph.js';

const tokens = new WeakMap();

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}

/** Only http(s) links are ever put into href/src. */
export function safeHttpUrl(value) {
  try {
    const u = new URL(String(value || ''));
    return u.protocol === 'https:' || u.protocol === 'http:' ? u.href : '';
  } catch {
    return '';
  }
}

/** Link to a title's IMDb page, or '' when the id is not a plain IMDb title id. */
export function imdbUrl(id) {
  return /^tt\d+$/.test(String(id || '')) ? `https://www.imdb.com/title/${id}/` : '';
}

/** "6.6", "7.0"; '' when there is no rating. */
export function imdbText(rating) {
  return typeof rating === 'number' && rating > 0 && rating <= 10 ? rating.toFixed(1) : '';
}

/** Names of the people at `list` (positions in the people table), as the panel shows them. */
export function peopleNames(people, list) {
  const out = [];
  for (const i of list || []) {
    const name = people.ka[i] || people.en[i];
    if (name) out.push({ name, alt: people.ka[i] && people.en[i] ? people.en[i] : '' });
  }
  return out;
}

/** TMDB serves multi-megabyte originals; ask for a phone-sized rendition instead. */
export function posterUrl(value) {
  const url = safeHttpUrl(value);
  return url.replace(/^(https?:\/\/image\.tmdb\.org\/t\/p\/)original\//, '$1w780/');
}

/** The same picture at thumbnail size, for the map card. */
export function thumbUrl(value) {
  return posterUrl(value).replace(/^(https?:\/\/image\.tmdb\.org\/t\/p\/)w780\//, '$1w300/');
}

/** "IMDb 6.6" linking to the title's IMDb page; null when the title has no IMDb id. */
export function imdbBadge(d) {
  const href = imdbUrl(d.imdbId);
  if (!href) return null;
  const a = el('a', 'imdb');
  a.href = href;
  a.target = '_blank';
  a.rel = 'noopener';
  const rating = imdbText(d.imdb);
  a.append(el('span', 'imdb-mark', 'IMDb'));
  if (rating) a.append(el('span', 'imdb-score', rating));
  a.setAttribute('aria-label', rating ? `IMDb რეიტინგი ${rating}` : 'IMDb-ის გვერდი');
  return a;
}

/**
 * @param {HTMLElement} root
 * @param {{set:string, p:number, index:object, meta:object, noDescription:boolean,
 *          onRecentre?:(p:number)=>void, onPerson?:(name:string)=>void,
 *          score?:number|null, isCenter?:boolean}} o
 */
export function showPanel(root, o) {
  const { set, p, index, meta, noDescription, onRecentre, onPerson, score = null, isCenter = false } = o;
  const token = {};
  tokens.set(root, token);
  const alive = () => tokens.get(root) === token;

  const ka = index.ka[p] || '';
  const en = index.en[p] || '';
  const year = index.year[p] || 0;
  const id = index.id[p];

  const frag = document.createDocumentFragment();

  // head: poster + titles
  const head = el('div', 'panel-head');
  const poster = el('div', 'poster');
  poster.hidden = true;
  const titles = el('div', 'titles');
  titles.append(el('h2', 'panel-title', ka || en || `#${id}`));
  const subParts = [];
  if (ka && en) subParts.push(en);
  if (year) subParts.push(String(year));
  if (subParts.length) titles.append(el('p', 'panel-sub', subParts.join(' · ')));
  const metaLine = el('p', 'panel-meta');
  metaLine.append(el('span', 'kind', set === 'serial' ? 'სერიალი' : 'ფილმი'), el('span', 'id', `ID ${id}`));
  if (isCenter) metaLine.append(el('span', 'pill', 'ცენტრი'));
  else if (score != null) metaLine.append(el('span', 'pill', `მსგავსება ${score}%`));
  titles.append(metaLine);
  head.append(poster, titles);
  frag.append(head);

  // genres
  const gs = index.g[p] || [];
  if (gs.length) {
    const tags = el('ul', 'tags');
    gs.forEach((gi, k) => {
      const li = el('li', 'tag');
      const dot = el('span', 'dot');
      dot.style.background = k === 0 ? genreColor(gi) : 'transparent';
      if (k !== 0) dot.classList.add('hollow');
      li.append(dot, el('span', null, meta.genres[gi] || '—'));
      tags.append(li);
    });
    frag.append(tags);
  }

  if (noDescription) {
    frag.append(el('p', 'notice', 'აღწერა არ არის — კავშირები მხოლოდ ჟანრითაა'));
  }

  const body = el('div', 'panel-desc');
  frag.append(body);

  // director and cast: filled in when the people table arrives
  const credits = el('div', 'credits');
  frag.append(credits);

  // actions
  const actions = el('div', 'panel-actions');
  const watch = el('a', 'btn primary watch');
  watch.append(el('span', null, 'უყურე g.movie-ზე'));
  watch.target = '_blank';
  watch.rel = 'noopener';
  watch.setAttribute('aria-disabled', 'true');
  actions.append(watch);
  if (!isCenter && onRecentre) {
    const around = el('button', 'btn around', 'ამის ირგვლივ აჩვენე');
    around.type = 'button';
    around.addEventListener('click', () => onRecentre(p));
    actions.append(around);
  }
  frag.append(actions);

  root.replaceChildren(frag);
  root.scrollTop = 0;

  function showLoading() {
    const sk = el('div', 'skeleton');
    sk.setAttribute('aria-label', 'იტვირთება');
    sk.append(el('span'), el('span'), el('span'));
    body.replaceChildren(sk);
  }

  function showError() {
    const box = el('div', 'load-error');
    box.setAttribute('role', 'alert');
    box.append(el('p', null, 'ვერ ჩაიტვირთა'), el('p', 'muted', 'შეამოწმე ინტერნეტი და სცადე თავიდან.'));
    const retry = el('button', 'btn', 'თავიდან ცდა');
    retry.type = 'button';
    retry.addEventListener('click', load);
    box.append(retry);
    body.replaceChildren(box);
  }

  function creditRow(label, names) {
    const row = el('div', 'credit');
    row.append(el('span', 'credit-label', label));
    const list = el('span', 'credit-names');
    for (const { name, alt } of names) {
      const b = el('button', 'person', name);
      b.type = 'button';
      b.title = alt ? `${alt} — ყველა ნამუშევარი` : 'ყველა ნამუშევარი';
      if (onPerson) b.addEventListener('click', () => onPerson(name));
      else b.disabled = true;
      list.append(b);
    }
    row.append(list);
    return row;
  }

  function showCredits(people) {
    const rows = [];
    const dir = peopleNames(people, people.dir[p]);
    const cast = peopleNames(people, people.cast[p]);
    if (dir.length) rows.push(creditRow(set === 'serial' ? 'ავტორი' : 'რეჟისორი', dir));
    if (cast.length) rows.push(creditRow('მსახიობები', cast));
    credits.replaceChildren(...rows);
  }

  function showDetail(d) {
    const badge = imdbBadge(d);
    if (badge) metaLine.append(badge);
    if (d.desc) body.replaceChildren(el('p', 'desc', d.desc));
    else if (noDescription) body.replaceChildren();
    else body.replaceChildren(el('p', 'muted', 'აღწერა არ არის.'));

    const href = safeHttpUrl(d.url);
    if (href) {
      watch.href = href;
      watch.removeAttribute('aria-disabled');
    }

    const src = posterUrl(d.img);
    if (src) {
      const picture = (url, onLoad) => {
        const img = new Image();
        img.alt = '';
        img.decoding = 'async';
        img.referrerPolicy = 'no-referrer';
        img.addEventListener('load', () => { if (alive()) onLoad(img); });
        img.src = url;
        return img;
      };
      let sharp = false;
      // A broken or unreachable poster simply never shows: the box stays hidden.
      const full = picture(src, (img) => {
        sharp = true;
        poster.replaceChildren(img);
        poster.hidden = false;
      });
      full.addEventListener('error', () => { if (alive() && !poster.firstChild) poster.hidden = true; });
      // The small rendition (often already cached by the map's card) stands in until the large one is there.
      const small = thumbUrl(d.img);
      if (small !== src) {
        picture(small, (img) => {
          if (sharp) return;
          img.className = 'poster-preview';
          poster.replaceChildren(img);
          poster.hidden = false;
        });
      }
    }
  }

  function load() {
    showLoading();
    loadDetail(set, p).then(
      (d) => { if (alive()) showDetail(d); },
      () => { if (alive()) showError(); },
    );
  }
  load();
  // No people file (an older data set, offline before it was cached): the panel simply has no credits.
  loadPeople(set).then((people) => { if (alive()) showCredits(people); }, () => {});
}
