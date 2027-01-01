export const MOST_UNGROUPED = 5;

export const FEWEST_PARTED = 2;

const SETTING_ROW = /<(?:RatingChoices|ContextMenu\.(?:CheckboxItem|RadioItem|RadioGroup))\b/g;

/** @param {string} code
 * @param {number} open index of the `<`
 * @returns {string}
 */
function tagAt(code, open) {
	let depth = 0;
	let quote = '';
	for (let at = open + 1; at < code.length; at++) {
		const char = code[at];
		if (quote) {
			if (char === '\\') at++;
			else if (char === quote) quote = '';
			continue;
		}
		if (char === "'" || char === '"' || char === '`') quote = char;
		else if (char === '{') depth++;
		else if (char === '}') depth--;
		else if (char === '>' && depth === 0) return code.slice(open, at + 1);
	}
	return code.slice(open);
}

/** @param {string} tag
 * @returns {'destroys' | 'setting' | 'acts' | 'either'}
 */
function kindOf(tag) {
	const destructive = /\sdestructive(?:\s*=\s*\{([^}]*)\})?(?=[\s/>])/.exec(tag);
	if (destructive) {
		const value = (destructive[1] ?? 'true').trim();
		if (value === 'true') return 'destroys';
		if (value !== 'false') return 'either';
	}
	if (/\s(?:checked|bind:checked)(?=[\s=/>])/.test(tag)) return 'setting';
	return 'acts';
}

/** @param {string} text @param {number} index */
function lineOf(text, index) {
	return text.slice(0, index).split('\n').length;
}

/** @param {string} code
 * @param {number} open index of the opening bracket
 * @returns {string | null}
 */
function balanced(code, open) {
	const pairs = { '(': ')', '[': ']', '{': '}' };
	/** @type {string[]} */
	const stack = [];
	let quote = '';
	for (let at = open; at < code.length; at++) {
		const char = code[at];
		if (quote) {
			if (char === '\\') at++;
			else if (char === quote) quote = '';
			continue;
		}
		if (char === "'" || char === '"' || char === '`') quote = char;
		else if (char in pairs) stack.push(pairs[/** @type {'(' | '[' | '{'} */ (char)]);
		else if (char === stack[stack.length - 1]) {
			stack.pop();
			if (stack.length === 0) return code.slice(open + 1, at);
		}
	}
	return null;
}

/** @param {string} inside
 * @returns {string[]}
 */
function elements(inside) {
	/** @type {string[]} */
	const out = [];
	let depth = 0;
	let quote = '';
	let start = 0;
	for (let at = 0; at < inside.length; at++) {
		const char = inside[at];
		if (quote) {
			if (char === '\\') at++;
			else if (char === quote) quote = '';
			continue;
		}
		if (char === "'" || char === '"' || char === '`') quote = char;
		else if ('([{'.includes(char)) depth++;
		else if (')]}'.includes(char)) depth--;
		else if (char === ',' && depth === 0) {
			out.push(inside.slice(start, at));
			start = at + 1;
		}
	}
	out.push(inside.slice(start));
	return out.map((one) => one.trim()).filter((one) => one !== '');
}

const BY_NAME = /^\.{0,3}[A-Za-z_$][\w$.]*\s*(?:\([\s\S]*\))?$/;

/** @param {string} verb */
const declaresItsPart = (verb) =>
	BY_NAME.test(verb) || /\bgroup\s*:/.test(verb) || /\bdestructive\s*:\s*true\b/.test(verb);

/** @param {string} code a file's code with its comments taken out
 * @param {{ primitive?: boolean }} [where] `primitive` for a file in `lib/components/common/`,
 *   the only place a line may be drawn
 * @returns {{ line: number, what: string }[]}
 */
export function menuFaultsIn(code, where = {}) {
	/** @type {{ line: number, what: string }[]} */
	const found = [];

	if (!where.primitive) {
		for (const match of code.matchAll(/<ContextMenuSeparator\b/g)) {
			found.push({
				line: lineOf(code, match.index),
				what: 'a line placed by hand (wrap each part in a ContextMenuGroup instead)'
			});
		}
	}

	const rows = [...code.matchAll(/<ContextMenuItem\b/g)];
	const grouped = /<ContextMenuGroup\b/.test(code);
	if (!grouped && !where.primitive) {
		const kinds = rows.map((row) => ({ at: row.index, kind: kindOf(tagAt(code, row.index)) }));
		for (const setting of code.matchAll(SETTING_ROW)) {
			kinds.push({ at: setting.index, kind: 'setting' });
		}
		kinds.sort((one, other) => one.at - other.at);
		const has = (/** @type {string} */ kind) => kinds.some((one) => one.kind === kind);
		const either = kinds.find((one) => one.kind === 'either');
		const destroys = kinds.find((one) => one.kind === 'destroys');
		const setting = kinds.find((one) => one.kind === 'setting');
		if (either) {
			found.push({
				line: lineOf(code, either.at),
				what: 'a row that may destroy drawn among the others with no ContextMenuGroup'
			});
		} else if (destroys && (has('acts') || has('setting'))) {
			found.push({
				line: lineOf(code, destroys.at),
				what: 'a row that destroys beside the others with no ContextMenuGroup'
			});
		} else if (setting && has('acts')) {
			found.push({
				line: lineOf(code, setting.at),
				what: 'a setting beside a row that acts with no ContextMenuGroup'
			});
		}
	}
	if (rows.length > MOST_UNGROUPED && !grouped) {
		found.push({
			line: lineOf(code, rows[MOST_UNGROUPED].index),
			what: `${rows.length} menu rows and no ContextMenuGroup`
		});
	}

	/** @type {Map<string, { verbs: string[], line: number }>} */
	const lists = new Map();
	/**
	 * @param {string} name
	 * @param {number} line
	 * @returns {{ verbs: string[], line: number }}
	 */
	const listOf = (name, line) => {
		/** @type {{ verbs: string[], line: number }} */
		const had = lists.get(name) ?? { verbs: [], line };
		lists.set(name, had);
		return had;
	};
	for (const match of code.matchAll(/\b([A-Za-z_$][\w$]*)\s*:\s*Verb\[\]\s*=\s*\[/g)) {
		const inside = balanced(code, match.index + match[0].length - 1) ?? '';
		listOf(match[1], lineOf(code, match.index)).verbs.push(...elements(inside));
	}
	for (const [name, list] of lists) {
		const push = new RegExp(String.raw`\b${name.replaceAll('$', '\\$')}\.push\(`, 'g');
		for (const match of code.matchAll(push)) {
			const argument = balanced(code, match.index + match[0].length - 1);
			if (argument !== null) list.verbs.push(...elements(argument));
		}
	}
	for (const [name, list] of lists) {
		if (list.verbs.length < FEWEST_PARTED) continue;
		const loose = list.verbs.filter((verb) => !declaresItsPart(verb));
		if (loose.length > 0) {
			found.push({
				line: list.line,
				what: `${list.verbs.length} verbs in \`${name}\`, ${loose.length} with no group`
			});
		}
	}

	return found.sort((one, other) => one.line - other.line);
}
