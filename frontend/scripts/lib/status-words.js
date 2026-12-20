// What `check_status_words.js` refuses, as a function of one string, for the unit suite.

import { loadVocabulary } from './vocabulary.js';

/** @returns {any} `status_words` in the vocabulary file. */
export function statusWords() {
	return /** @type {any} */ (loadVocabulary()).status_words;
}

const COUNT = /^[\d,]+\+?\s+(?:(?:files?|runs?|steps?|tasks?)\s+)?/i;
const CLAUSE = /\s\u2014\s|,\s|:\s/;

/** @param {string} text the state its first clause says, count and unit taken off, lower case */
export function stateSaid(text) {
	const clause = text.trim().replace(/\.$/, '').split(CLAUSE)[0] ?? '';
	const word = clause.replace(COUNT, '').trim();
	// A word alone is a state only as a label writes one, with its capital: "sent" alone is a key.
	return word === clause && !/^[A-Z]/.test(word) ? '' : word.toLowerCase();
}

/**
 * The retired word `text` says in place of a decided one, or null; `where` is its file under src.
 *
 * @param {string} text
 * @param {string} where
 * @returns {{ word: string, instead: string } | null}
 */
export function retiredStatusIn(text, where, words = statusWords()) {
	const said = stateSaid(text);
	if (!said) return null;
	const found = words.retired.find(
		(/** @type {{ word: string }} */ one) => one.word.toLowerCase() === said
	);
	if (!found) return null;
	const playback =
		words.playback.words.includes(found.word) &&
		words.playback.screens.some((/** @type {string} */ screen) => where.includes(screen));
	const exempt = words.not_a_status.some(
		(/** @type {{ word: string, file: string }} */ one) =>
			one.file === where && one.word.toLowerCase() === said
	);
	return playback || exempt ? null : found;
}
