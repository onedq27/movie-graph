// Pure filtering over a columnar index ({id, ka, en, year, g, nd}) and, when it is
// loaded, the people table ({ka, en, cast, dir}). No DOM.

const prepared = new WeakMap();
const preparedPeople = new WeakMap();
const PERSON_MIN = 2;   // shorter queries would match half of all names

export function normalize(s) {
  return String(s ?? '').normalize('NFKC').toLowerCase().replace(/\s+/g, ' ').trim();
}

function prep(index) {
  let c = prepared.get(index);
  if (!c) {
    c = {
      ka: index.ka.map(normalize),
      en: index.en.map(normalize),
      ids: index.id.map(String),
    };
    prepared.set(index, c);
  }
  return c;
}

// 0 = title starts with the query, 1 = a word starts with it, 2 = anywhere, -1 = no match.
function rank(text, q) {
  const at = text.indexOf(q);
  if (at < 0) return -1;
  if (at === 0) return 0;
  if (text[at - 1] === ' ' || text.indexOf(' ' + q, at - 1) >= 0) return 1;
  return 2;
}

/**
 * People whose name (Georgian or original) starts with the query or has a word starting with it.
 * @returns {Uint8Array|null} one flag per person, null when nobody matches
 */
function peopleMask(people, q) {
  if (q.length < PERSON_MIN || /^\d+$/.test(q)) return null;
  let c = preparedPeople.get(people);
  if (!c) {
    c = { ka: people.ka.map(normalize), en: people.en.map(normalize), q: null, mask: null };
    preparedPeople.set(people, c);
  }
  if (c.q === q) return c.mask;
  const n = c.ka.length;
  const mask = new Uint8Array(n);
  let any = false;
  for (let i = 0; i < n; i++) {
    const a = rank(c.ka[i], q);
    if (a === 0 || a === 1) { mask[i] = 1; any = true; continue; }
    const b = c.en[i] ? rank(c.en[i], q) : -1;
    if (b === 0 || b === 1) { mask[i] = 1; any = true; }
  }
  c.q = q;
  c.mask = any ? mask : null;
  return c.mask;
}

function firstHit(list, mask) {
  if (list) for (let k = 0; k < list.length; k++) if (mask[list[k]]) return list[k];
  return -1;
}

/**
 * Why a title is in the results when its own title does not match: the director or actor found.
 * @returns {{role: 'dir'|'cast', name: string}|null}
 */
export function personMatch(index, people, p, query) {
  const q = normalize(query);
  if (!people || !q) return null;
  const mask = peopleMask(people, q);
  if (!mask) return null;
  const c = prep(index);
  if (rank(c.ka[p], q) >= 0 || rank(c.en[p], q) >= 0) return null;
  let i = firstHit(people.dir[p], mask);
  if (i >= 0) return { role: 'dir', name: people.ka[i] || people.en[i] };
  i = firstHit(people.cast[p], mask);
  return i >= 0 ? { role: 'cast', name: people.ka[i] || people.en[i] } : null;
}

/**
 * @param index columnar index
 * @param {{query?: string, genres?: number[], people?: object|null}} filter
 * @returns {number[]} positions, best first
 *
 * - digits-only query: exact id, then ids starting with the digits (ascending),
 *   then titles containing the digits (e.g. "1917", "300").
 * - other query: case-insensitive substring over ka and en; prefix matches first,
 *   newest id first within a group. With `people`, titles whose director or cast has a
 *   matching name follow the title matches, newest id first.
 * - genres: an item must have ALL of them.
 * - nothing set: every position, newest id first.
 */
export function filterItems(index, { query = '', genres = [], people = null } = {}) {
  const n = index.id.length;
  const q = normalize(query);
  const g = index.g;
  const need = genres.length;
  const passes = need === 0
    ? () => true
    : (p) => {
        const have = g[p];
        if (have.length < need) return false;
        for (let k = 0; k < need; k++) if (!have.includes(genres[k])) return false;
        return true;
      };

  const out = [];
  if (!q) {
    for (let p = n - 1; p >= 0; p--) if (passes(p)) out.push(p);
    return out;
  }

  const c = prep(index);
  const buckets = [[], [], []];
  const scanTitles = (skip) => {
    for (let p = n - 1; p >= 0; p--) {
      if (skip && skip.has(p)) continue;
      if (!passes(p)) continue;
      const a = rank(c.ka[p], q);
      const b = rank(c.en[p], q);
      const r = a < 0 ? b : b < 0 ? a : Math.min(a, b);
      if (r >= 0) buckets[r].push(p);
    }
    return buckets[0].concat(buckets[1], buckets[2]);
  };

  if (/^\d+$/.test(q)) {
    const digits = q.replace(/^0+(?=\d)/, '');
    let exact = -1;
    for (let p = 0; p < n; p++) {
      const s = c.ids[p];
      if (!s.startsWith(digits) || !passes(p)) continue;
      if (s.length === digits.length) exact = p;
      else out.push(p);
    }
    if (exact >= 0) out.unshift(exact);
    return out.concat(scanTitles(new Set(out)));
  }
  const hits = scanTitles(null);
  const mask = people ? peopleMask(people, q) : null;
  if (!mask) return hits;
  const seen = new Uint8Array(n);
  for (let i = 0; i < hits.length; i++) seen[hits[i]] = 1;
  for (let p = n - 1; p >= 0; p--) {
    if (seen[p] || !passes(p)) continue;
    if (firstHit(people.dir[p], mask) >= 0 || firstHit(people.cast[p], mask) >= 0) hits.push(p);
  }
  return hits;
}
