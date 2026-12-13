// What `check_accessible_names.js` holds every press to, as functions a test can drive.
//
// Two faults, read from markup with its comments taken out:
//
//   - a press with no name: a `<button>`, an `<a href>`, a `Pressable` or anything with
//     `role="button"` whose children are only pictures (an `<img>`, a `<canvas>`, a `<video>`, an
//     `<svg>`, an `Icon`) or nothing at all, and that carries no `aria-label`, `aria-labelledby` or
//     `title`. A screen reader says "button" and nothing else.
//   - a focus with no role: a plain element given a `tabindex` and a click handler and no `role`.
//     A screen reader lands on it and cannot say what it is.
//
// A tag that spreads props (`{...rest}`) is not judged on its name: the spread may carry one, and
// one with `aria-hidden="true"` is not read out at all. Words written as an expression (`{label}`,
// `{@render children()}`) count as words, and so does a picture that names itself (an `Icon` with a
// `label`, an `<img>` with an `alt`).

import { tagEnd } from './button-glyphs.js';

/** The presses read for a name. A component is read by its own name; an element by its tag. */
const PRESSES = /<(button|a|Pressable|[a-z][a-z0-9-]*)\b/g;

/** What draws a picture and no words. */
const PICTURES = new Set(['img', 'canvas', 'video', 'svg', 'path', 'picture', 'source', 'Icon']);

/** Elements that are a control by themselves, so a tabindex and a click on them need no role. */
const NATIVE = new Set(['button', 'a', 'input', 'select', 'textarea', 'summary', 'details']);

/**
 * Whether the opening tag carries the attribute, written plainly or as the `{name}` shorthand.
 *
 * @param {string} tag
 * @param {string} name
 */
function has(tag, name) {
	return new RegExp(String.raw`\s(${name}=|\{${name}\})`).test(tag);
}

/**
 * The words a press's children draw, and the tags they draw with.
 *
 * @param {string} children
 * @returns {{ words: string, tags: string[] }}
 */
function read(children) {
	let text = '';
	let at = 0;
	/** @type {string[]} */
	const tags = [];
	for (const match of children.matchAll(/<(\/?)([A-Za-z][A-Za-z0-9.-]*)/g)) {
		if (match.index < at) continue;
		text += children.slice(at, match.index);
		const tag = tagEnd(children, match.index);
		const end = tag === null ? children.length : tag.end;
		// A named picture names the press: an `Icon` given a `label`, an `<img>` given an `alt`.
		const opening = children.slice(match.index, end);
		const named = /\s(label|alt)=(?!"")/.test(opening) || /\s\{(label|alt)\}/.test(opening);
		if (match[1] === '') tags.push(named ? 'named picture' : match[2]);
		at = end;
	}
	text += children.slice(at);
	const words = text
		.replace(/\{[#:/][^}]*\}/g, '')
		.replace(/\{@const[^}]*\}/g, '')
		.replace(/\s+/g, ' ')
		.trim();
	return { words, tags };
}

/**
 * Where the element opened at `open` closes, counting nested elements of the same name.
 *
 * @param {string} code
 * @param {string} name
 * @param {number} from just past the opening tag
 */
function closeOf(code, name, from) {
	const either = new RegExp(String.raw`<(/?)${name}(?=[\s>/])`, 'g');
	either.lastIndex = from;
	let depth = 1;
	for (const match of code.matchAll(either)) {
		if (match[1] === '/') {
			if (--depth === 0) return match.index;
			continue;
		}
		const tag = tagEnd(code, match.index);
		if (tag && !tag.selfClosing) depth++;
	}
	return -1;
}

/**
 * Every fault in one file's markup.
 *
 * @param {string} code a component with its comments taken out
 * @returns {{ unnamed: { line: number, what: string }[], roleless: { line: number, what: string }[], presses: number }}
 */
export function accessibleNameFaultsIn(code) {
	/** @type {{ line: number, what: string }[]} */
	const unnamed = [];
	/** @type {{ line: number, what: string }[]} */
	const roleless = [];
	let presses = 0;
	// The markup only: a script block's `<a` in a string or a comparison is not a tag.
	const markup = code.replace(/<(script|style)\b[^>]*>[\s\S]*?<\/\1>/g, (block) =>
		block.replace(/[^\n]/g, ' ')
	);
	for (const match of markup.matchAll(PRESSES)) {
		const name = match[1];
		const tag = tagEnd(markup, match.index);
		if (tag === null) continue;
		const opening = markup.slice(match.index, tag.end);
		const line = markup.slice(0, match.index).split('\n').length;
		const isPress =
			name === 'button' ||
			name === 'Pressable' ||
			(name === 'a' && has(opening, 'href')) ||
			/\srole="button"/.test(opening);

		if (!NATIVE.has(name) && /^[a-z]/.test(name)) {
			const focusable = has(opening, 'tabindex');
			const clicked = has(opening, 'onclick');
			if (focusable && clicked && !has(opening, 'role')) {
				roleless.push({ line, what: `a <${name}> with a tabindex and a click and no role` });
			}
		}

		if (!isPress) continue;
		presses++;
		// A spread may carry the name; a press hidden from the reader has nothing to be named for.
		if (/\{\.\.\./.test(opening) || /\saria-hidden="true"/.test(opening)) continue;
		if (has(opening, 'aria-label') || has(opening, 'aria-labelledby') || has(opening, 'title')) {
			continue;
		}
		let children = '';
		if (!tag.selfClosing) {
			const close = closeOf(markup, name, tag.end);
			children = close === -1 ? '' : markup.slice(tag.end, close);
		}
		const { words, tags } = read(children);
		if (words !== '') continue;
		if (tags.some((one) => !PICTURES.has(one))) continue;
		const holds = tags.length === 0 ? 'nothing' : [...new Set(tags)].join(', ');
		unnamed.push({ line, what: `a ${name === 'a' ? 'link' : name} holding ${holds} and no name` });
	}
	return { unnamed, roleless, presses };
}
