// Loads the Data Contract files from data/. All URLs are relative.
// Promises are memoised; a failed load is forgotten so a retry really refetches.

let metaPromise = null;
let meta = null;
const indexCache = new Map();  // set -> Promise<{index, nb: null until loadNb}>
const nbCache = new Map();     // set -> Promise<nb>
const chunkCache = new Map();  // `${set}.${k}` -> Promise<{desc, img, url}>
const xyCache = new Map();     // set -> Promise<{x, y}>
const peopleCache = new Map(); // set -> Promise<{ka, en, cast, dir}>
const cardCache = new Map();   // set -> Promise<{img, imdb, imdbId}>

/** [chunk number, offset inside the chunk] for position p. */
export function chunkOf(p, chunkSize) {
  return [Math.floor(p / chunkSize), p % chunkSize];
}

/** Position of an id in the ascending index.id array, or -1. */
export function posOfId(index, id) {
  const ids = index.id;
  let lo = 0;
  let hi = ids.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (ids[mid] === id) return mid;
    if (ids[mid] < id) lo = mid + 1;
    else hi = mid - 1;
  }
  return -1;
}

export function dataUrl(name, version) {
  return version ? `data/${name}?v=${encodeURIComponent(version)}` : `data/${name}`;
}

/**
 * URL of a data file of export `m` (meta.json). The file's own content tag goes into the URL,
 * so a file that did not change between two exports keeps its URL and its cached copy.
 * Exports without tags fall back to the export's version.
 */
export function fileUrl(m, name) {
  const tag = m.files && typeof m.files[name] === 'string' ? m.files[name] : '';
  return dataUrl(name, tag || m.version);
}

async function getJson(url, init) {
  const res = await fetch(url, init);
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  return res.json();
}

function memo(cache, key, make) {
  let pr = cache.get(key);
  if (!pr) {
    pr = make();
    cache.set(key, pr);
    pr.catch(() => { if (cache.get(key) === pr) cache.delete(key); });
  }
  return pr;
}

export function loadMeta() {
  if (!metaPromise) {
    const pr = getJson(dataUrl('meta.json'), { cache: 'no-cache' }).then((m) => {
      if (!m || !m.sets || !Array.isArray(m.genres)) throw new Error('meta.json: unexpected shape');
      meta = m;
      return m;
    });
    metaPromise = pr;
    pr.catch(() => { if (metaPromise === pr) metaPromise = null; });
  }
  return metaPromise;
}

/**
 * The index of a set: all the list, the search and the map need. Resolves to one object per set,
 * {index, nb}; `nb` (the neighbours, three times the size and only drawn by the graph) is null
 * until loadNb has brought it.
 */
export function loadIndex(set) {
  return memo(indexCache, set, async () => {
    const m = meta || await loadMeta();
    if (!m.sets[set]) throw new Error(`unknown set: ${set}`);
    return { index: await getJson(fileUrl(m, `${set}.index.json`)), nb: null };
  });
}

/** The neighbours of a set; also stored as `nb` on the object loadIndex resolves to. */
export function loadNb(set) {
  return memo(nbCache, set, async () => {
    const m = meta || await loadMeta();
    if (!m.sets[set]) throw new Error(`unknown set: ${set}`);
    const [data, nb] = await Promise.all([loadIndex(set), getJson(fileUrl(m, `${set}.nb.json`))]);
    data.nb = nb;
    return nb;
  });
}

/** Index and neighbours together. */
export async function loadSet(set) {
  const [data] = await Promise.all([loadIndex(set), loadNb(set)]);
  return data;
}

/** Map coordinates ({x: [0..1000], y: [0..1000]}, one entry per position). Fetched on demand. */
export function loadXY(set) {
  return memo(xyCache, set, async () => {
    const m = meta || await loadMeta();
    const [{ index }, xy] = await Promise.all([
      loadIndex(set),
      getJson(fileUrl(m, `${set}.xy.json`)),
    ]);
    const n = index.id.length;
    if (!xy || !Array.isArray(xy.x) || !Array.isArray(xy.y) || xy.x.length !== n || xy.y.length !== n) {
      throw new Error(`${set}.xy.json: unexpected shape`);
    }
    return xy;
  });
}

/**
 * Directors and cast: {ka: [name], en: [original name or ''], cast: [[person]], dir: [[person]]},
 * cast/dir having one entry per position. Fetched after the index: search and the panel work without it.
 */
export function loadPeople(set) {
  return memo(peopleCache, set, async () => {
    const m = meta || await loadMeta();
    const [{ index }, people] = await Promise.all([
      loadIndex(set),
      getJson(fileUrl(m, `${set}.people.json`)),
    ]);
    const n = index.id.length;
    const ok = people && Array.isArray(people.ka) && Array.isArray(people.en) && people.ka.length === people.en.length
      && Array.isArray(people.cast) && Array.isArray(people.dir) && people.cast.length === n && people.dir.length === n;
    if (!ok) throw new Error(`${set}.people.json: unexpected shape`);
    return people;
  });
}

/**
 * Picture and IMDb data of every title ({img, imdb, imdbId}, one entry per position): what the
 * map's card shows, in one file, so picking a dot needs no detail chunk first.
 */
export function loadCard(set) {
  return memo(cardCache, set, async () => {
    const m = meta || await loadMeta();
    const [{ index }, card] = await Promise.all([
      loadIndex(set),
      getJson(fileUrl(m, `${set}.card.json`)),
    ]);
    const n = index.id.length;
    const ok = card && ['img', 'imdb', 'imdbId'].every((k) => Array.isArray(card[k]) && card[k].length === n);
    if (!ok) throw new Error(`${set}.card.json: unexpected shape`);
    return card;
  });
}

/** Picture and IMDb data of one title: from the card file, else (older data, offline) from its detail chunk. */
export function loadCardOf(set, p) {
  return loadCard(set).then(
    (card) => ({ img: card.img[p] || '', imdb: typeof card.imdb[p] === 'number' ? card.imdb[p] : null, imdbId: card.imdbId[p] || '' }),
    () => loadDetail(set, p),
  );
}

export async function loadDetail(set, p) {
  const m = meta || await loadMeta();
  const size = (m.sets[set] && m.sets[set].chunkSize) || 500;
  const [k, off] = chunkOf(p, size);
  const chunk = await memo(chunkCache, `${set}.${k}`, () => getJson(fileUrl(m, `${set}.d.${k}.json`)));
  return {
    desc: chunk.desc[off] || '',
    img: chunk.img[off] || '',
    url: chunk.url[off] || '',
    imdb: chunk.imdb && typeof chunk.imdb[off] === 'number' ? chunk.imdb[off] : null,
    imdbId: (chunk.imdbId && chunk.imdbId[off]) || '',
  };
}
