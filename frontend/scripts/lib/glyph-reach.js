/** @type {ReadonlyMap<string, string>}
 */
export const KNOWN_GLYPH_REACHES = new Map([
	['lib/components/common/KeptPill.svelte|.kept .name .icon', 'the pill holds no button'],
	['lib/components/common/Note.svelte|.caution .icon', "the note's own mark"],
	['lib/components/shell/PageHeader.svelte|h1 .icon', 'a heading holds no button'],
	['lib/settings-ui/Appearance.svelte|.what .icon', 'the preview holds no button'],
	['lib/settings-ui/SettingsTitle.svelte|.settings-title .icon', 'a heading holds no button']
]);

const INK = /(?:^|[;{\s])(?:color|fill)\s*:/;

/** @param {string} selector
 * @returns {string}
 */
export function unwrapGlobal(selector) {
	let out = '';
	for (let i = 0; i < selector.length;) {
		if (selector.startsWith(':global(', i)) {
			let depth = 0;
			let j = i + ':global'.length;
			for (; j < selector.length; j++) {
				if (selector[j] === '(') depth++;
				else if (selector[j] === ')' && --depth === 0) break;
			}
			out += selector.slice(i + ':global('.length, j);
			i = j + 1;
		} else {
			out += selector[i];
			i++;
		}
	}
	return out
		.replace(/\s+/g, ' ')
		.replace(/\s*([>+~])\s*/g, ' $1 ')
		.trim();
}

/** @param {string} list
 * @returns {string[]}
 */
export function splitSelectors(list) {
	/** @type {string[]} */
	const parts = [];
	let depth = 0;
	let start = 0;
	for (let i = 0; i < list.length; i++) {
		if (list[i] === '(') depth++;
		else if (list[i] === ')') depth--;
		else if (list[i] === ',' && depth === 0) {
			parts.push(list.slice(start, i));
			start = i + 1;
		}
	}
	parts.push(list.slice(start));
	return parts.map((one) => one.trim()).filter(Boolean);
}

/** @param {string} selector
 * @returns {boolean}
 */
export function reachesGlyph(selector) {
	/** @type {string[]} */
	const tokens = [];
	let depth = 0;
	let word = '';
	for (const char of selector) {
		if (char === '(') depth++;
		if (char === ')') depth--;
		if (depth === 0 && char === ' ') {
			if (word) tokens.push(word);
			word = '';
		} else word += char;
	}
	if (word) tokens.push(word);
	if (tokens.length < 2) return false;
	const last = tokens[tokens.length - 1];
	const before = tokens[tokens.length - 2];
	const namesIcon = /\.icon(?![\w-])/.test(last.replace(/\([^)]*\)/g, ''));
	return namesIcon && !['>', '+', '~'].includes(before);
}

/**
 * @typedef {{ file: string, text: string }} Source
 * @typedef {{ file: string, selector: string }} Reach
 */

/** @param {Source[]} sources
 * @returns {Reach[]}
 */
export function glyphReaches(sources) {
	/** @type {Reach[]} */
	const found = [];
	for (const { file, text } of sources) {
		const style = text.match(/<style[^>]*>([\s\S]*?)<\/style>/);
		if (!style) continue;
		for (const rule of style[1].matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
			if (!INK.test(`;${rule[2]}`)) continue;
			for (const one of splitSelectors(rule[1])) {
				const selector = unwrapGlobal(one);
				if (reachesGlyph(selector)) found.push({ file, selector });
			}
		}
	}
	return found;
}

/** @param {Reach[]} reaches
 * @param {ReadonlyMap<string, string>} [known]
 * @returns {{ fresh: Reach[], stale: string[] }}
 */
export function againstKnownGlyphs(reaches, known = KNOWN_GLYPH_REACHES) {
	const seen = new Set(reaches.map((one) => `${one.file}|${one.selector}`));
	return {
		fresh: reaches.filter((one) => !known.has(`${one.file}|${one.selector}`)),
		stale: [...known.keys()].filter((key) => !seen.has(key))
	};
}
