import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));

/** @typedef {{
 *   pattern: string,
 *   example: string,
 *   case?: boolean,
 *   instead?: string,
 *   american?: string
 * }} PatternEntry
 */

/** @typedef {'retired_words' | 'insider_phrases' | 'contractions' | 'phrasing' | 'spelling' | 'typography' | 'paths' | 'lower_case_names' | 'plainer_words' | 'capital_names'} PatternList The lists of entries. */

/** @typedef {{
 *   wrong_words: { word: string, instead: string, why?: string }[],
 *   scoped_wrong_words: { word: string, instead: string, scope: string }[],
 *   sign_in: { screens: string[], words: string[] },
 *   scopes: Record<string, string[]>,
 *   allowed_sentences: { phrases: string[], labels: { text: string, file: string, why: string }[] },
 *   retired_headings: { old: string, now: string }[],
 *   verbs: {
 *     allowed: { verb: string, use: string, scope?: string }[],
 *     also_allowed: { verb: string, why: string, scope?: string }[],
 *     replaces: (PatternEntry & { instead: string })[]
 *   },
 *   proper_names: { words: string[], phrases: string[] },
 *   retired_words: PatternEntry[],
 *   insider_phrases: PatternEntry[],
 *   contractions: PatternEntry[],
 *   phrasing: PatternEntry[],
 *   spelling: PatternEntry[],
 *   typography: PatternEntry[],
 *   paths: PatternEntry[],
 *   lower_case_names: PatternEntry[],
 *   plainer_words: PatternEntry[],
 *   capital_names: PatternEntry[],
 *   copy_rules: Record<string, { vale: string, level: string, message: string }>,
 *   row_shape: RowShape
 * }} Vocabulary
 */

/** @typedef {{
 *   label_words: number,
 *   help_words: number,
 *   help_sentences: number,
 *   word: string,
 *   sentence_end: string,
 *   pane_files: string,
 *   label_kinds: string[],
 *   help_kinds: string[],
 *   levels: Record<string, string>,
 *   label_opening: PatternEntry[],
 *   person: PatternEntry[],
 *   help_opening: PatternEntry[],
 *   help_negation: PatternEntry[],
 *   examples: { kind: 'label' | 'help', text: string, faults: string[] }[]
 * }} RowShape
 */

/** @typedef {{ pattern: RegExp, instead: string }} Rule One check's rule, compiled. */
/** @typedef {{ found: string, instead: string }} Offence What one rule found, and the word to use. */

export const VOCABULARY = join(HERE, '..', '..', '..', 'tests', 'gates', 'data', 'vocabulary.json');

/** @type {PatternList[]}
 */
export const RATCHETED = [];

/** @type {PatternList[]}
 */
export const HELD_AT_ZERO = [
	'spelling',
	'typography',
	'plainer_words',
	'capital_names',
	'paths',
	'lower_case_names',
	'retired_words',
	'insider_phrases',
	'contractions',
	'phrasing'
];

export const CHECKS = ['wrong_words', ...RATCHETED];

/** @type {Vocabulary | null} */
let loaded = null;

/** @returns {Vocabulary}
 */
export function loadVocabulary() {
	if (loaded === null) {
		loaded = /** @type {Vocabulary} */ (JSON.parse(readFileSync(VOCABULARY, 'utf8')));
	}
	return loaded;
}

/** @param {Pick<PatternEntry, 'pattern' | 'case'>} entry
 * @returns {RegExp}
 */
export function compilePattern(entry) {
	return new RegExp(entry.pattern, entry.case ? 'g' : 'gi');
}

/** @param {string} word */
const escape = (word) => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** @param {string} word
 * @returns {RegExp}
 */
export const wordPattern = (word) => {
	const head = /^\w/.test(word) ? '\\b' : '';
	const tail = /\w$/.test(word) ? '\\b' : '';
	return new RegExp(`${head}${escape(word)}${tail}`, 'gi');
};

/** @param {string} name
 * @returns {string[]}
 */
export function scope(name) {
	return loadVocabulary().scopes[name];
}

/** @param {string} where
 * @returns {Map<string, string>} each wrong word, and the word to use instead
 */
export function wrongWordsFor(where) {
	const data = loadVocabulary();
	/** @type {Map<string, string>} */
	const words = new Map(data.wrong_words.map((entry) => [entry.word, entry.instead]));
	if (data.sign_in.screens.some((screen) => where.includes(screen))) {
		for (const word of data.sign_in.words) words.delete(word);
	}
	for (const entry of data.scoped_wrong_words) {
		if (scope(entry.scope).some((fragment) => where.includes(fragment))) {
			words.set(entry.word, entry.instead);
		}
	}
	return words;
}

/** @type {Map<string, Rule[]>} */
const cache = new Map();

/** @param {string} check
 * @param {string} where
 * @returns {Rule[]}
 */
function rulesFor(check, where) {
	if (check === 'wrong_words') {
		return [...wrongWordsFor(where)].map(([word, instead]) => ({
			pattern: wordPattern(word),
			instead
		}));
	}
	let rules = cache.get(check);
	if (rules === undefined) {
		rules = loadVocabulary()[/** @type {PatternList} */ (check)].map((entry) => ({
			pattern: compilePattern(entry),
			instead: entry.instead ?? entry.american ?? ''
		}));
		cache.set(check, rules);
	}
	return rules;
}

/** @param {string} check
 * @param {string} text
 * @param {string} [where]
 * @returns {Offence[]}
 */
export function offences(check, text, where = '') {
	const { phrases, labels } = loadVocabulary().allowed_sentences;
	if (phrases.some((allowed) => text.includes(allowed))) return [];
	if (labels.some((one) => one.text === text && where.includes(one.file))) return [];
	/** @type {Offence[]} */
	const out = [];
	for (const { pattern, instead } of rulesFor(check, where)) {
		pattern.lastIndex = 0;
		for (const match of text.matchAll(pattern)) out.push({ found: match[0], instead });
	}
	return out;
}

/** @param {string} [where]
 * @returns {string[]}
 */
export function verbs(where = '') {
	const table = loadVocabulary().verbs;
	return [...table.allowed, ...table.also_allowed]
		.filter((one) => !one.scope || scope(one.scope).some((fragment) => where.includes(fragment)))
		.map((one) => one.verb);
}

/** @param {string} label
 * @param {string} [where]
 * @returns {boolean}
 */
export function startsWithAVerb(label, where = '') {
	const words = label.replace(/^[^A-Za-z]+/, '').toLowerCase();
	return verbs(where).some((verb) => {
		const lowered = verb.toLowerCase();
		return (
			words === lowered || [' ', ',', ':'].some((after) => words.startsWith(`${lowered}${after}`))
		);
	});
}

/** @param {string} label
 */
export function isBusyLabel(label) {
	return /^\p{Lu}\p{Ll}+ing\u2026$/u.test(label.trim());
}

/** @param {string} label
 */
export function isReportLabel(label) {
	return /^(?:\p{Lu}\p{Ll}+ed|Nothing to \p{Ll}+)$/u.test(label.trim());
}

/** @param {string} label
 * @returns {string}
 */
export function verbInstead(label) {
	for (const entry of loadVocabulary().verbs.replaces) {
		if (new RegExp(entry.pattern, 'i').test(label.trim())) return entry.instead;
	}
	return 'a verb from the table in tests/gates/data/vocabulary.json';
}

/** @returns {{ where: string, pattern: RegExp, example: string }[]}
 */
export function everyExample() {
	const data = loadVocabulary();
	return [
		...[...RATCHETED, ...HELD_AT_ZERO].flatMap((name) =>
			data[name].map((entry) => ({
				where: `${name}: ${entry.pattern}`,
				pattern: compilePattern(entry),
				example: entry.example
			}))
		),
		...data.verbs.replaces.map((entry) => ({
			where: `verbs.replaces: ${entry.pattern}`,
			pattern: compilePattern(entry),
			example: entry.example
		})),
		...copyRuleEntries().map(({ where, entry }) => ({
			where: `${where}: ${entry.pattern}`,
			pattern: compilePattern(entry),
			example: entry.example
		}))
	];
}

const ROW_PATTERN_LISTS = ['label_opening', 'person', 'help_opening', 'help_negation'];

/** @returns {{ where: string, entry: PatternEntry & { passes: string } }[]}
 */
function copyRuleEntries() {
	const data = /** @type {any} */ (loadVocabulary());
	return [
		...Object.keys(data.copy_rules).flatMap((name) =>
			data[name].map((/** @type {any} */ entry) => ({ where: name, entry }))
		),
		...ROW_PATTERN_LISTS.flatMap((name) =>
			data.row_shape[name].map((/** @type {any} */ entry) => ({
				where: `row_shape.${name}`,
				entry
			}))
		)
	];
}

export function everyPass() {
	return copyRuleEntries().map(({ where, entry }) => ({
		where: `${where}: ${entry.pattern}`,
		pattern: compilePattern(entry),
		passes: entry.passes
	}));
}

/** @param {'label' | 'help'} kind
 * @param {string} text
 * @returns {string[]}
 */
export function rowFaults(kind, text) {
	const shape = /** @type {any} */ (loadVocabulary()).row_shape;
	const words = (text.match(new RegExp(shape.word, 'g')) ?? []).length;
	/** @param {string} name */
	const hits = (name) =>
		shape[name].some((/** @type {PatternEntry} */ entry) => {
			const pattern = compilePattern(entry);
			return pattern.test(text);
		});
	const found = [];
	if (kind === 'label') {
		if (words > shape.label_words) found.push('label_words');
		if (/[.?!]$/.test(text.trimEnd())) found.push('label_sentence');
		if (hits('label_opening')) found.push('label_opening');
	} else {
		if (words > shape.help_words) found.push('help_words');
		const ends = (text.trim().match(new RegExp(shape.sentence_end, 'g')) ?? []).length;
		if (ends > shape.help_sentences) found.push('help_sentences');
		if (hits('help_opening')) found.push('help_opening');
		if (hits('help_negation')) found.push('help_negation');
	}
	if (hits('person')) found.push('person');
	return found;
}

/** @param {string} file the path under `src`
 * @param {string} kind what `copy.js` found it by
 * @param {boolean} [control] whether it names what a control does (a menu row, a button): a verb,
 *   so never a row's label
 * @returns {'label' | 'help' | null}
 */
export function rowKind(file, kind, control = false) {
	const shape = /** @type {any} */ (loadVocabulary()).row_shape;
	if (control || !file.startsWith(shape.pane_files)) return null;
	if (shape.label_kinds.includes(kind)) return 'label';
	if (shape.help_kinds.includes(kind)) return 'help';
	return null;
}

export function rowFaultsCounted() {
	const levels = /** @type {any} */ (loadVocabulary()).row_shape.levels;
	return Object.keys(levels).filter((fault) => levels[fault] !== 'suggestion');
}

const A_WORD = /[A-Za-z0-9][A-Za-z0-9'\u2019./+-]*/g;

/** @param {string} word */
const shouting = (word) => word === word.toUpperCase() && word !== word.toLowerCase();

/** @param {string} word
 */
export function isAName(word) {
	const names = loadVocabulary().proper_names.words;
	if (names.includes(word) || shouting(word)) return true;
	if (/['\u2019]s$/.test(word) && word.length > 2) return isAName(word.slice(0, -2));
	const stem = word.slice(0, -1);
	return word.endsWith('s') && stem.length >= 2 && (names.includes(stem) || shouting(stem));
}

/** @param {string} label
 * @returns {string[]}
 */
export function notSentenceCase(label) {
	let judged = label;
	for (const phrase of loadVocabulary().proper_names.phrases)
		judged = judged.replaceAll(phrase, '');
	const words = judged.match(A_WORD) ?? [];
	return words.slice(1).filter((word) => /^[A-Z]/.test(word) && !isAName(word));
}

/** @param {string} text
 */
export function labelShaped(text) {
	const said = text.trim();
	return (
		said !== '' &&
		said.split(/\s+/).length <= 6 &&
		!/[.?!:]$/.test(said) &&
		!/[.?!] /.test(said) &&
		!said.includes(': ')
	);
}

const COUNT_WORDS =
	'files?|pictures?|photos?|videos?|clips?|people|persons?|faces?|folders?|tags?|Sites?|usernames?|' +
	'items?|tasks?|jobs?|matches|results?|loops?|collections?|Photo Sets?|downloads?|links?|guests?|' +
	'users?|rows?|shoots?|frames?|cookies?|copies|groups?|more|queued|selected';

const RAW_GAP = new RegExp(
	String.raw`\$?\{\s*([^{}]*?)\s*\}[ \t]+(?:${COUNT_WORDS})\b(?!\s*=)`,
	'g'
);
const RAW_DIGITS = new RegExp(String.raw`(?<![\w.,/:#+-])(\d{4,})[ \t]+(?:${COUNT_WORDS})\b`, 'g');

const BARE =
	/^[A-Za-z_$][\w$]*(?:\??\.[A-Za-z_$][\w$]*|\[[\w$]+\])*(?:\s*[-+]\s*(?:\d+|[A-Za-z_$][\w$.]*))*$/;

const NOT_A_COUNT =
	/(?:version|port|px|pixels?|percent|year|width|height|site|label|name|href|note|unit)$/i;

const NOT_A_NUMBER = new Set(['else', 'each', 'if', 'await', 'then', 'catch', 'true', 'false']);

const ALONE = /<([a-z][\w-]*)\b([^<>]*?)>\s*\{\s*([^{}]*?)\s*\}\s*<\/\1\s*>/g;
const PAIRED = /(\$?)\{\s*([^{}]*?)\s*\}[ \t]+\$?\{([^{}]*)\}/g;

const NUMBER_NAMES = /^(?:n|count|total|length|skipped|changed|offered)$/;

const UNITS = /\b(?:stars?|seconds?|minutes?|hours?|days?)\b/;

/** @param {string} expression
 */
const lastName = (expression) =>
	expression
		.split(/[.\s+-]/)
		.filter(Boolean)
		.pop() ?? '';

/** @param {string} expression
 */
const couldBeANumber = (expression) =>
	BARE.test(expression) &&
	!NOT_A_NUMBER.has(expression) &&
	!/^COPY\b/.test(expression) &&
	!NOT_A_COUNT.test(lastName(expression));

/** @param {string} source
 * @returns {{ offset: number, found: string }[]}
 */
export function rawCounts(source) {
	/** @type {{ offset: number, found: string }[]} */
	const out = [];
	for (const match of source.matchAll(RAW_GAP)) {
		const expression = match[1] ?? '';
		const last =
			expression
				.split(/[.\s+-]/)
				.filter(Boolean)
				.pop() ?? '';
		if (!BARE.test(expression) || NOT_A_NUMBER.has(expression) || NOT_A_COUNT.test(last)) continue;
		out.push({ offset: match.index ?? 0, found: match[0] });
	}
	for (const match of source.matchAll(RAW_DIGITS)) {
		out.push({ offset: match.index ?? 0, found: match[0] });
	}
	for (const match of source.matchAll(ALONE)) {
		const expression = match[3] ?? '';
		const last = lastName(expression);
		if (!couldBeANumber(expression) || /^(?:value|rating)$/.test(last)) continue;
		const classes = (/\bclass="([^"]*)"/.exec(match[2] ?? '')?.[1] ?? '').split(/\s+/);
		if (!classes.includes('count') && !/^(?:n|total|length)$/.test(last)) continue;
		out.push({ offset: match.index ?? 0, found: match[0] });
	}
	for (const match of source.matchAll(PAIRED)) {
		const [, dollar, expression = '', second = ''] = match;
		if (!couldBeANumber(expression) || UNITS.test(second)) continue;
		if (!dollar && !second.includes('?')) continue;
		const asked = new RegExp(`^\\s*${escape(expression)}\\s*[=!<>]`);
		if (!NUMBER_NAMES.test(lastName(expression)) && !asked.test(second)) continue;
		out.push({ offset: match.index ?? 0, found: match[0] });
	}
	return out;
}
