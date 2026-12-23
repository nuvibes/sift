// What `check_unseen_name.js` refuses, as a function of one component's text, so the unit suite can
// hand it lines and watch it refuse them.

import { withoutComments } from './tree.js';

const STYLE = /<style\b[^>]*>([\s\S]*?)<\/style>/g;

/**
 * The line of every `.unseen` a component's own stylesheet names, scoped or `:global`.
 *
 * Only the style block is read: a `one.unseen` in a script is a value, not a class.
 *
 * @param {string} text the whole component
 * @returns {number[]}
 */
export function unseenRulesIn(text) {
	const code = withoutComments(text);
	/** @type {number[]} */
	const lines = [];
	for (const block of code.matchAll(STYLE)) {
		const from = block.index + block[0].indexOf('>') + 1;
		for (const found of block[1].matchAll(/\.unseen(?![\w-])/g)) {
			lines.push(code.slice(0, from + found.index).split('\n').length);
		}
	}
	return lines;
}
