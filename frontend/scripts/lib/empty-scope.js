/** @param {string} text @param {number} index */
function lineOf(text, index) {
	return text.slice(0, index).split('\n').length;
}

/** @param {string} code
 * @param {number} start
 */
function tagAt(code, start) {
	let depth = 0;
	let quote = '';
	for (let at = start; at < code.length; at++) {
		const char = code[at];
		if (quote) {
			if (char === quote) quote = '';
			continue;
		}
		if (depth === 0 && (char === '"' || char === "'")) quote = char;
		else if (char === '{') depth++;
		else if (char === '}') depth--;
		else if (char === '>' && depth === 0) return code.slice(start, at + 1);
	}
	return code.slice(start);
}

/** @param {string} code
 * @returns {{ line: number, what: string }[]}
 */
export function unscopedEmptiesIn(code) {
	/** @type {{ line: number, what: string }[]} */
	const found = [];
	for (const match of code.matchAll(/<Empty\b/g)) {
		const tag = tagAt(code, match.index);
		const bare = tag.replace(/\{[^{}]*\}/g, '{}');
		const line = lineOf(code, match.index);
		if (/\squiet(?=[\s=/>])/.test(bare)) {
			found.push({ line, what: 'the quiet flag (write scope="block")' });
		} else if (!/\sscope=/.test(bare)) {
			found.push({ line, what: 'no scope (scope="page" or scope="block")' });
		}
	}
	return found;
}
