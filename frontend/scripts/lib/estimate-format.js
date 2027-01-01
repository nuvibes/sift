const UNIT = String.raw`(?:s|m|h|d|min|mins|minutes?|hr|hrs|hours?|days?)`;

const SHAPES = [
	{
		what: 'a figure of time left',
		find: new RegExp(String.raw`(?:\}|\b\d+(?:\.\d+)?)\s?${UNIT}\s+left\b`, 'g')
	},
	{
		what: 'an estimate worded by hand',
		find: new RegExp(String.raw`\babout \$?\{[^}]*\}\s?(?:to \$?\{|${UNIT}\b)`, 'gi')
	}
];

/**
 * @param {string} text
 * @param {number} index
 */
function lineOf(text, index) {
	return text.slice(0, index).split('\n').length;
}

/** @param {string} code
 * @returns {{ line: number, what: string }[]}
 */
export function estimatesWrittenIn(code) {
	/** @type {Map<number, string>} */
	const found = new Map();
	for (const shape of SHAPES) {
		for (const match of code.matchAll(shape.find)) {
			found.set(lineOf(code, match.index), shape.what);
		}
	}
	return [...found].sort((a, b) => a[0] - b[0]).map(([line, what]) => ({ line, what }));
}
