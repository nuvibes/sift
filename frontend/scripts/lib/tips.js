// The readings behind `check_tips.js`: which greyed controls say why, which controls wear a Label and
// a Hint at once, and which bare `title` attributes reach an element through a component.

/** Where each tag opens: its name and the index of its `<`. Closing tags are left out. */
function* tagsIn(code) {
	for (const match of code.matchAll(/<([A-Za-z][\w.:-]*)(?=[\s/>])/g)) {
		yield { name: match[1], at: match.index };
	}
}

/** The text of the tag opening at `at`, up to its own `>`, skipping braces so `() => x` is inside. */
export function tagText(code, at) {
	let depth = 0;
	for (let i = at + 1; i < code.length; i += 1) {
		const ch = code[i];
		if (ch === '{') depth += 1;
		else if (ch === '}') depth -= 1;
		else if (ch === '>' && depth === 0) return code.slice(at, i + 1);
	}
	return code.slice(at);
}

/** Whether the tag greys its control: `disabled`, `disabled={...}` or `{disabled}`, never `={false}`. */
export function greys(tag) {
	const inner = tag.replace(/\{[^{}]*\}/g, (part) => (part === '{disabled}' ? ' disabled ' : ' '));
	const bare = /\sdisabled(?=[\s/>]|$)/.test(inner);
	const valued = /\sdisabled=\{(?!false\})/.test(tag);
	return bare || valued;
}

/**
 * A control that only hands its own `disabled` prop on: the reason is its caller's to give, so the
 * caller is where the Hint goes.
 */
export function handsOn(tag) {
	return (
		/\sdisabled=\{disabled\}|\s\{disabled\}/.test(tag) && !/\sdisabled=\{(?!disabled\})/.test(tag)
	);
}

/** Greyed exactly while its own spinner turns, which already says why: `{busy} disabled={busy}`. */
export function greyedOnlyWhileBusy(tag) {
	const busy = /\sbusy=\{([^{}]*)\}/.exec(tag)?.[1] ?? (/\s\{busy\}/.test(tag) ? 'busy' : null);
	const greyed = /\sdisabled=\{([^{}]*)\}/.exec(tag)?.[1];
	return busy !== null && greyed !== undefined && busy.trim() === greyed.trim();
}

/** How deep inside `name` elements the index is, counting opens and closes before it. */
function depthIn(code, at, name) {
	const before = code.slice(0, at);
	const opens = [...before.matchAll(new RegExp(`<${name}(?=[\\s>])`, 'g'))].filter(
		(one) => !/\/>\s*$/.test(tagText(before, one.index))
	).length;
	const closes = [...before.matchAll(new RegExp(`</${name}>`, 'g'))].length;
	return opens - closes;
}

/** Whether the index sits inside a Hint, or a Label given a heading (a glyph tab's Hint). */
export function insideAHint(code, at) {
	return depthIn(code, at, 'Hint') > 0;
}

/**
 * Every greyed control in a component's markup without a Hint around it, as 1-based line numbers.
 * Script and style blocks are skipped; a component's comments must already be blanked.
 */
export function greyedWithoutAHint(code) {
	const markup = code
		.replace(/<script[^>]*>[\s\S]*?<\/script>/g, (block) => block.replace(/[^\n]/g, ' '))
		.replace(/<style[^>]*>[\s\S]*?<\/style>/g, (block) => block.replace(/[^\n]/g, ' '));
	const lines = [];
	for (const { name, at } of tagsIn(markup)) {
		if (name === 'Hint' || name === 'Tooltip' || name === 'fieldset' || name === 'option') continue;
		const tag = tagText(markup, at);
		if (!greys(tag) || handsOn(tag) || greyedOnlyWhileBusy(tag)) continue;
		if (insideAHint(markup, at)) continue;
		lines.push(markup.slice(0, at).split('\n').length);
	}
	return lines;
}

/** A Hint and a Label on one control: one written straight inside the other. */
export function labelAndHint(code) {
	const lines = [];
	for (const [outer, inner] of [
		['Hint', 'Tooltip'],
		['Tooltip', 'Hint']
	]) {
		for (const match of code.matchAll(new RegExp(`<${outer}(?=[\\s>])`, 'g'))) {
			const end = code.indexOf(`</${outer}>`, match.index);
			if (end < 0) continue;
			const body = code.slice(match.index + tagText(code, match.index).length, end);
			if (new RegExp(`<${inner}(?=[\\s>])`).test(body)) {
				lines.push(code.slice(0, match.index).split('\n').length);
			}
		}
	}
	return lines;
}

/** A Label given a heading outside the primitives: a Hint built by hand. */
export function headingOnALabel(code) {
	const lines = [];
	for (const match of code.matchAll(/<Tooltip(?=[\s>])/g)) {
		if (/\sheading=/.test(tagText(code, match.index))) {
			lines.push(code.slice(0, match.index).split('\n').length);
		}
	}
	return lines;
}

/** The markup alone: script and style blocks blanked, line numbers kept. */
function markupOf(code) {
	return code
		.replace(/<script[^>]*>[\s\S]*?<\/script>/g, (block) => block.replace(/[^\n]/g, ' '))
		.replace(/<style[^>]*>[\s\S]*?<\/style>/g, (block) => block.replace(/[^\n]/g, ' '));
}

/**
 * Whether a component hands what it is not given by name straight to an element, `title`
 * included: it spreads its rest onto an element and does not take `title` as its own prop.
 */
export function passesTitleOn(code) {
	const own = /let\s*\{([\s\S]*?)\}\s*(?::\s*[\w<>]+\s*)?=\s*\$props\(\)/.exec(code);
	if (own && /(^|[\s,{])title\b/.test(own[1])) return false;
	const markup = markupOf(code);
	for (const { name, at } of tagsIn(markup)) {
		if (name[0] !== name[0].toLowerCase()) continue;
		if (/\{\s*\.\.\.\w+\s*\}/.test(tagText(markup, at))) return true;
	}
	return false;
}

/**
 * A bare `title` the other gate cannot see: `{title}` on an element, or `title` given to a
 * component that passes it on to one (`leaky`, the names `passesTitleOn` found).
 */
export function titleThroughAComponent(code, leaky) {
	const markup = markupOf(code);
	const lines = [];
	for (const { name, at } of tagsIn(markup)) {
		// Quoted values blanked: `aria-label="Cancel: {title}"` names no attribute.
		const tag = tagText(markup, at).replace(/"[^"]*"/g, '""');
		const element = name[0] === name[0].toLowerCase();
		const shorthand = /\s\{title\}(?=[\s/>])/.test(tag);
		const named = /\stitle=/.test(tag);
		if ((element && shorthand) || (!element && leaky.has(name) && (shorthand || named))) {
			lines.push({ line: markup.slice(0, at).split('\n').length, name });
		}
	}
	return lines;
}
