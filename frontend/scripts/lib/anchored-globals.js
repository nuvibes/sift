/** @type {ReadonlyMap<string, string>}
 */
export const SHARED_BY_DESIGN = new Map([
	[
		'ui-menu',
		'the one menu surface every menu, select and suggestion list opens, and the `.item` rows a menu draws on it'
	],
	[
		'section-stack',
		'a page of settings groups: SectionHeading draws the hairline between the groups on it'
	]
]);

/** @type {ReadonlyMap<string, string>}
 */
export const KNOWN_REACHES = new Map();

/** @param {string} markup
 * @returns {Set<string>}
 */
export function classesWritten(markup) {
	/** @type {Set<string>} */
	const owned = new Set();
	/** @param {string} text */
	const add = (text) => {
		for (const word of text.match(/[A-Za-z][\w-]*/g) ?? []) owned.add(word);
	};
	for (const found of markup.matchAll(/[\w]*[Cc]lass(?:Name)?\s*=\s*"([^"]*)"/g)) add(found[1]);
	for (const found of markup.matchAll(/[\w]*[Cc]lass(?:Name)?\s*=\s*'([^']*)'/g)) add(found[1]);
	for (const found of markup.matchAll(/[\w]*[Cc]lass(?:Name)?\s*=\s*\{([^}]*)\}/g)) add(found[1]);
	for (const found of markup.matchAll(/class:([\w-]+)/g)) owned.add(found[1]);
	return owned;
}

/** @param {string} selector
 * @returns {string[]}
 */
export function firstCompound(selector) {
	const head = selector.trim().split(/[\s>+~]+/)[0] ?? '';
	return (head.match(/\.([\w-]+)/g) ?? []).map((one) => one.slice(1));
}

/**
 * @typedef {{ file: string, text: string }} Source
 * @typedef {{ file: string, selector: string, first: string, others: string[] }} Loose
 */

/** @param {Source[]} sources
 * @returns {Loose[]}
 */
export function looseGlobals(sources) {
	/** @type {Map<string, Set<string>>} */
	const writers = new Map();
	/** @type {Map<string, Set<string>>} */
	const writes = new Map();
	for (const { file, text } of sources) {
		const at = text.indexOf('<style');
		const owned = classesWritten(at === -1 ? text : text.slice(0, at));
		writes.set(file, owned);
		for (const name of owned) {
			if (!writers.has(name)) writers.set(name, new Set());
			writers.get(name)?.add(file);
		}
	}

	/** @type {Loose[]} */
	const loose = [];
	for (const { file, text } of sources) {
		const at = text.indexOf('<style');
		if (at === -1) continue;
		const owned = writes.get(file) ?? new Set();
		for (const line of text.slice(at).split('\n')) {
			const trimmed = line.trim();
			if (!trimmed.startsWith(':global(')) continue;
			let closes = -1;
			for (let i = ':global'.length, depth = 0; i < trimmed.length; i++) {
				if (trimmed[i] === '(') depth++;
				else if (trimmed[i] === ')' && --depth === 0) {
					closes = i;
					break;
				}
			}
			if (closes === -1) continue;
			const inside = trimmed.slice(':global('.length, closes);
			const tail = trimmed
				.slice(closes + 1)
				.replace(/\s*[{,]\s*$/, '')
				.trim();
			if (tail.length > 0) continue;

			const head = firstCompound(inside);
			if (head.length === 0) continue;
			const selector = trimmed.replace(/\s*[{,]\s*$/, '');
			if (head.some((one) => SHARED_BY_DESIGN.has(one))) continue;
			const mine = head.filter((one) => owned.has(one));
			if (mine.length === 0) {
				loose.push({ file, selector, first: head[0], others: [] });
				continue;
			}
			const alone = mine.find((one) => (writers.get(one)?.size ?? 0) <= 1);
			if (alone !== undefined) continue;
			const others = [...(writers.get(mine[0]) ?? [])].filter((one) => one !== file).sort();
			loose.push({ file, selector, first: mine[0], others });
		}
	}
	return loose;
}

/** @param {Loose[]} loose
 * @param {ReadonlyMap<string, string>} [known]
 * @returns {{ fresh: Loose[], stale: string[] }}
 */
export function againstKnown(loose, known = KNOWN_REACHES) {
	const seen = new Set(loose.map((one) => `${one.file}|${one.first}`));
	return {
		fresh: loose.filter((one) => !known.has(`${one.file}|${one.first}`)),
		stale: [...known.keys()].filter((key) => !seen.has(key))
	};
}
