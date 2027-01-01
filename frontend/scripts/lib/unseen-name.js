import { withoutComments } from './tree.js';

const STYLE = /<style\b[^>]*>([\s\S]*?)<\/style>/g;

/** @param {string} text the whole component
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
