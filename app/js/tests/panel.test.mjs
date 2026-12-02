import { test } from 'node:test';
import assert from 'node:assert/strict';
import { imdbText, imdbUrl, peopleNames } from '../panel.js';

test('imdbUrl only builds links for plain IMDb title ids', () => {
  assert.equal(imdbUrl('tt0800080'), 'https://www.imdb.com/title/tt0800080/');
  assert.equal(imdbUrl(''), '');
  assert.equal(imdbUrl(undefined), '');
  assert.equal(imdbUrl('tt08/../x'), '');
  assert.equal(imdbUrl('javascript:alert(1)'), '');
});

test('imdbText shows one decimal, nothing without a rating', () => {
  assert.equal(imdbText(6.6), '6.6');
  assert.equal(imdbText(7), '7.0');
  assert.equal(imdbText(null), '');
  assert.equal(imdbText(0), '');
  assert.equal(imdbText('7.1'), '');
});

test('peopleNames: Georgian name with the original as a hint, original alone otherwise', () => {
  const people = { ka: ['ედვარდ ნორტონი', 'Louis Leterrier', ''], en: ['Edward Norton', '', 'Only Latin'] };
  assert.deepEqual(peopleNames(people, [1, 0, 2]), [
    { name: 'Louis Leterrier', alt: '' },
    { name: 'ედვარდ ნორტონი', alt: 'Edward Norton' },
    { name: 'Only Latin', alt: '' },
  ]);
  assert.deepEqual(peopleNames(people, undefined), []);
});

import { thumbUrl } from '../panel.js';

test('thumbUrl asks TMDB for a small rendition and leaves other hosts alone', () => {
  assert.equal(thumbUrl('https://image.tmdb.org/t/p/original/abc.jpg'), 'https://image.tmdb.org/t/p/w300/abc.jpg');
  assert.equal(thumbUrl('https://images.g.movie/movies/backdrop/x/original.webp'), 'https://images.g.movie/movies/backdrop/x/original.webp');
  assert.equal(thumbUrl('javascript:alert(1)'), '');
});
