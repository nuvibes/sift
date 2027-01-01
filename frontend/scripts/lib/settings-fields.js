import { withoutComments } from './tree.js';

const BARE_FIELD = /<Field(?=[\s>/])/g;

/** @param {string} source
 * @returns {number}
 */
export function bareFieldsIn(source) {
	return [...withoutComments(source).matchAll(BARE_FIELD)].length;
}
