const SHAPES = [
	{ what: 'a locale date or time method', find: /\.toLocale(?:Date|Time)String\s*\(/g },
	{ what: "a Date's fixed-English string", find: /\.to(?:Date|Time|UTC)String\s*\(/g },
	{
		what: 'an Intl date formatter',
		find: /\bIntl\s*\.\s*(?:DateTimeFormat|RelativeTimeFormat)\b/g
	},
	{
		what: "a Date's toLocaleString",
		find: /\bnew Date\((?:[^()]|\([^()]*\))*\)\s*\.toLocaleString\s*\(/g
	},
	{
		what: 'toLocaleString with a date or time option',
		find: /\.toLocaleString\s*\([^)]*\b(?:dateStyle|timeStyle|weekday|month|day|hour|minute|timeZone)\s*:/g
	},
	{
		what: 'a date built by hand',
		find: /\$\{[^}]*\.get(?:UTC)?(?:FullYear|Month|Date|Hours|Minutes|Seconds)\(\)/g
	},
	{
		what: 'a second ladder of relative words',
		find: /(?:\}|\d)\s?(?:[a-z]+\s)?ago\b/g
	},
	{
		what: 'a second ladder of relative words',
		find: /\bin \$\{[^}]*\}\s?(?:s|m|h|d|min|mins|minutes|hr|hrs|hours|days)\b/g
	}
];

/** @param {string} code
 * @returns {Set<string>}
 */
function datesNamedIn(code) {
	/** @type {Set<string>} */
	const names = new Set();
	for (const found of code.matchAll(/\b(?:const|let|var)\s+(\w+)\s*=\s*new Date\(/g)) {
		names.add(found[1]);
	}
	for (const found of code.matchAll(/\b(\w+)\s*:\s*Date\b/g)) names.add(found[1]);
	return names;
}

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
export function datesWrittenIn(code) {
	/** @type {Map<number, string>} */
	const found = new Map();
	for (const shape of SHAPES) {
		for (const match of code.matchAll(shape.find)) {
			found.set(lineOf(code, match.index), shape.what);
		}
	}
	for (const name of datesNamedIn(code)) {
		const bound = new RegExp(String.raw`\b${name}\s*\.toLocaleString\s*\(`, 'g');
		for (const match of code.matchAll(bound)) {
			found.set(lineOf(code, match.index), "a Date's toLocaleString");
		}
	}
	return [...found].sort((a, b) => a[0] - b[0]).map(([line, what]) => ({ line, what }));
}
