// The readings behind `check_tips.js`: which greyed controls say why, which controls wear a Label and
// a Hint at once, and which bare `title` attributes reach an element through a component.

/** @param {string} code whose opening tags are given, each its name and the index of its `<` */
function* tagsIn(code) {
	for (const match of code.matchAll(/<([A-Za-z][\w.:-]*)(?=[\s/>])/g)) {
		yield { name: match[1], at: match.index };
	}
}

/**
 * The text of the tag opening at `at`, up to its own `>`, skipping braces so `() => x` is inside.
 * @param {string} code
 * @param {number} at
 */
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

/**
 * @param {string} text
 * @param {number} from the braces' opening; the answer is the index after their close
 */
function pastBraces(text, from) {
	let depth = 0;
	for (let i = from; i < text.length; i += 1) {
		if (text[i] === '{') depth += 1;
		else if (text[i] === '}' && (depth -= 1) === 0) return i + 1;
	}
	return text.length;
}

/**
 * The tag's own attributes by name, each with the expression in its braces: `{name}` is
 * `name`, a bare word is `true`. Another attribute's value is never read as one, so
 * `inert={disabled}` holds no `disabled`.
 * @param {string} tag
 */
export function attributesOf(tag) {
	const found = new Map();
	let i = /^<[\w.:-]+/.exec(tag)?.[0].length ?? 0;
	while (i < tag.length) {
		if (tag[i] === '{') {
			const end = pastBraces(tag, i);
			const inner = tag.slice(i + 1, end - 1).trim();
			if (/^[A-Za-z_$][\w$]*$/.test(inner)) found.set(inner, inner);
			i = end;
			continue;
		}
		const name = /^[^\s=/>{}"']+/.exec(tag.slice(i))?.[0];
		if (!name) {
			i += 1;
			continue;
		}
		i += name.length;
		if (tag[i] !== '=') {
			found.set(name, 'true');
			continue;
		}
		i += 1;
		const quote = tag[i] === '"' || tag[i] === "'" ? tag[i] : null;
		if (tag[i] === '{') {
			const end = pastBraces(tag, i);
			found.set(name, tag.slice(i + 1, end - 1).trim());
			i = end;
		} else if (quote) {
			let end = i + 1;
			while (end < tag.length && tag[end] !== quote) {
				end = tag[end] === '{' ? pastBraces(tag, end) : end + 1;
			}
			found.set(name, tag.slice(i, end + 1));
			i = end + 1;
		} else {
			const word = /^[^\s>]*/.exec(tag.slice(i))?.[0] ?? '';
			found.set(name, word);
			i += word.length;
		}
	}
	return found;
}

/** @param {string} expression split at each `||` outside every bracket */
function reasonsIn(expression) {
	const parts = [];
	let depth = 0;
	let from = 0;
	for (let i = 0; i < expression.length; i += 1) {
		if ('([{'.includes(expression[i])) depth += 1;
		else if (')]}'.includes(expression[i])) depth -= 1;
		else if (depth === 0 && expression.startsWith('||', i)) {
			parts.push(expression.slice(from, i));
			i += 1;
			from = i + 1;
		}
	}
	return [...parts, expression.slice(from)].map((one) => one.replace(/\s+/g, ' ').trim());
}

/** @param {string} tag greyed by `disabled`, `disabled={...}` or `{disabled}`, never `={false}` */
export function greys(tag) {
	const value = attributesOf(tag).get('disabled');
	return value !== undefined && value !== 'false';
}

/** What a person has not done yet, or a thing there is none of: never a press in flight. */
const LASTING = /(?:^|[(|&\s])!(?!=)|\.length\b|\.trim\(|(?<!!)=== ''/;

/** @param {string} one the whole of it one `momentary(...)` call, about a press in flight */
function isMomentary(one) {
	if (!one.startsWith('momentary(') || LASTING.test(one)) return false;
	let depth = 0;
	for (let i = 'momentary'.length; i < one.length; i += 1) {
		if (one[i] === '(') depth += 1;
		else if (one[i] === ')' && (depth -= 1) === 0) return i === one.length - 1;
	}
	return false;
}

/** @param {string} tag whose reasons are given, but for a press in flight and its own spinner */
function owed(tag) {
	const attributes = attributesOf(tag);
	const busy = attributes.has('busy') ? reasonsIn(attributes.get('busy')) : [];
	return reasonsIn(attributes.get('disabled') ?? '').filter(
		(one) => !busy.includes(one) && !isMomentary(one)
	);
}

/**
 * A control that only hands its own `disabled` prop on: the Hint is its caller's to give.
 * @param {string} tag
 */
export function handsOn(tag) {
	const left = owed(tag);
	return left.length > 0 && left.every((one) => one === 'disabled');
}

/**
 * Greyed only while a press is being answered: its own spinner turns, which already says why
 * (`{busy} disabled={busy}`), or the code names it (`disabled={momentary(saving)}`).
 * @param {string} tag
 */
export function greyedOnlyInFlight(tag) {
	return greys(tag) && owed(tag).length === 0;
}

/**
 * The components that draw the `why` they take in a Hint, or hand it to one that does.
 * @param {Map<string, string>} files
 */
export function sayTheirWhy(files) {
	const takes = [...files].filter(([, code]) =>
		/let\s*\{[^}]*\bwhy\b[\s\S]*?\}\s*(?::\s*[\w<>]+\s*)?=\s*\$props\(\)/.test(code)
	);
	const said = new Set();
	for (let grew = true; grew;) {
		grew = false;
		for (const [name, code] of takes) {
			if (said.has(name)) continue;
			const markup = markupOf(code);
			const draws = [...tagsIn(markup)].some(({ name: tag, at }) => {
				if (tag !== 'Hint' && !said.has(tag)) return false;
				const attributes = attributesOf(tagText(markup, at));
				const given = attributes.get(tag === 'Hint' ? 'sentence' : 'why') ?? '';
				return /\bwhy\b/.test(given);
			});
			if (draws) {
				said.add(name);
				grew = true;
			}
		}
	}
	return said;
}

/**
 * How deep inside `name` elements the index is, counting opens and closes before it.
 * @param {string} code
 * @param {number} at
 * @param {string} name
 */
function depthIn(code, at, name) {
	const before = code.slice(0, at);
	const opens = [...before.matchAll(new RegExp(`<${name}(?=[\\s>])`, 'g'))].filter(
		(one) => !/\/>\s*$/.test(tagText(before, one.index))
	).length;
	const closes = [...before.matchAll(new RegExp(`</${name}>`, 'g'))].length;
	return opens - closes;
}

/**
 * @param {string} code
 * @param {number} at inside a Hint, or a Label given a heading (a glyph tab's Hint)
 */
export function insideAHint(code, at) {
	return depthIn(code, at, 'Hint') > 0;
}

/**
 * Whether a MenuButton's trigger, greyed by the same expression, sits in a Hint inside it.
 * @param {string} markup
 * @param {string} name
 * @param {number} at
 */
function triggerSaysWhy(markup, name, at) {
	if (name !== 'MenuButton') return false;
	const door = tagText(markup, at);
	const why = attributesOf(door).get('disabled');
	const from = at + door.length;
	const end = markup.indexOf('</MenuButton>', from);
	if (end < 0) return false;
	const inside = markup.slice(from, end);
	return [...tagsIn(inside)].some(
		(one) =>
			attributesOf(tagText(inside, one.at)).get('disabled') === why && insideAHint(inside, one.at)
	);
}

/**
 * Every greyed control in a component's markup without a Hint around it, as 1-based line numbers.
 * Script and style blocks are skipped; a component's comments must already be blanked. `saying` is
 * the names `sayTheirWhy` found.
 * @param {string} code
 * @param {Set<string>} [saying]
 */
export function greyedWithoutAHint(code, saying = new Set()) {
	const markup = markupOf(code);
	const lines = [];
	for (const { name, at } of tagsIn(markup)) {
		if (name === 'Hint' || name === 'Tooltip' || name === 'fieldset' || name === 'option') continue;
		const tag = tagText(markup, at);
		if (!greys(tag) || handsOn(tag) || greyedOnlyInFlight(tag)) continue;
		if (saying.has(name) && attributesOf(tag).has('why')) continue;
		if (insideAHint(markup, at) || triggerSaysWhy(markup, name, at)) continue;
		lines.push(markup.slice(0, at).split('\n').length);
	}
	return lines;
}

/** @param {string} code holding a Hint and a Label on one control, one straight inside the other */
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

/** @param {string} code holding a Label given a heading: a Hint built by hand */
export function headingOnALabel(code) {
	const lines = [];
	for (const match of code.matchAll(/<Tooltip(?=[\s>])/g)) {
		if (/\sheading=/.test(tagText(code, match.index))) {
			lines.push(code.slice(0, match.index).split('\n').length);
		}
	}
	return lines;
}

/** @param {string} code whose script and style blocks are blanked, line numbers kept */
function markupOf(code) {
	return code
		.replace(/<script[^>]*>[\s\S]*?<\/script>/g, (block) => block.replace(/[^\n]/g, ' '))
		.replace(/<style[^>]*>[\s\S]*?<\/style>/g, (block) => block.replace(/[^\n]/g, ' '));
}

/**
 * Whether a component hands what it is not given by name straight to an element, `title`
 * included: it spreads its rest onto an element and does not take `title` as its own prop.
 * @param {string} code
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
 * @param {string} code
 * @param {Set<string>} leaky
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
