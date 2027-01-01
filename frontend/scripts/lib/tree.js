import { readdir, readFile, writeFile } from 'node:fs/promises';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));

export const FRONTEND = join(HERE, '..', '..');
export const SOURCE = join(FRONTEND, 'src');
export const BASELINES = join(FRONTEND, 'scripts', 'gate-baselines.json');

/** @param {string} dir
 * @param {string[]} [extensions]
 * @returns {Promise<string[]>}
 */
export async function everyFile(dir, extensions = ['.svelte']) {
	/** @type {string[]} */
	const found = [];
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		if (entry.name === 'node_modules' || entry.name.startsWith('.')) continue;
		const full = join(dir, entry.name);
		if (entry.isDirectory()) {
			if (entry.name === 'generated' && full.includes(join('src', 'lib'))) continue;
			found.push(...(await everyFile(full, extensions)));
		} else if (extensions.some((one) => entry.name.endsWith(one))) found.push(full);
	}
	return found;
}

/** @param {string} dir
 */
export const everySvelteFile = (dir) => everyFile(dir, ['.svelte']);

/** @param {string} path
 * @returns {string}
 */
export const fromSource = (path) => relative(SOURCE, path).replaceAll('\\', '/');

/** @param {string} text
 * @param {{ markup?: boolean, block?: boolean, line?: boolean }} [options] which kinds to take out:
 *   markup comments, block comments, line comments; all three unless one is turned off.
 * @returns {string}
 */
export function withoutComments(text, options = {}) {
	return strip(text, options, () => {});
}

/** @param {string} text
 * @param {{ markup?: boolean, block?: boolean, line?: boolean }} [options]
 * @returns {{ offset: number, line: number, text: string }[]}
 */
export function commentsIn(text, options = {}) {
	/** @type {{ offset: number, line: number, text: string }[]} */
	const found = [];
	strip(text, options, (offset, comment) => {
		found.push({ offset, line: text.slice(0, offset).split('\n').length, text: comment });
	});
	return found.sort((a, b) => a.offset - b.offset);
}

/** @param {string} text
 * @param {{ markup?: boolean, block?: boolean, line?: boolean }} options
 * @param {(offset: number, comment: string) => void} seen
 * @returns {string}
 */
function strip(text, { markup = true, block = true, line = true }, seen) {
	/** @param {string} found */
	const blank = (found) => found.replace(/[^\n]/g, ' ');
	/**
	 * @param {string} part
	 * @param {number} base where `part` starts in `text`
	 */
	const code = (part, base) => {
		let out = '';
		let i = 0;
		const n = part.length;
		while (i < n) {
			const c = part[i];
			if (c === "'" || c === '"' || c === '`') {
				let j = i + 1;
				while (j < n && part[j] !== c) {
					if (part[j] === '\\') j++;
					else if (c !== '`' && part[j] === '\n') break;
					j++;
				}
				out += part.slice(i, Math.min(j + 1, n));
				i = j + 1;
				continue;
			}
			if (block && c === '/' && part[i + 1] === '*') {
				const j = part.indexOf('*/', i + 2);
				const end = j < 0 ? n : j + 2;
				const found = part.slice(i, end);
				seen(base + i, found);
				out += blank(found);
				i = end;
				continue;
			}
			if (line && c === '/' && part[i + 1] === '/' && !(i > 0 && ':\\'.includes(part[i - 1]))) {
				let j = part.indexOf('\n', i);
				if (j < 0) j = n;
				const found = part.slice(i, j);
				seen(base + i, found);
				out += blank(found);
				i = j;
				continue;
			}
			out += c;
			i++;
		}
		return out;
	};
	/**
	 * @param {string} part
	 * @param {number} base
	 */
	const prose = (part, base) =>
		markup
			? part.replace(
					/<!--[\s\S]*?-->/g,
					(/** @type {string} */ found, /** @type {number} */ offset) => {
						seen(base + offset, found);
						return blank(found);
					}
				)
			: part;

	const BLOCK = /<(script|style)\b[^>]*>[\s\S]*?<\/\1>/g;
	if (!BLOCK.test(text)) return code(text, 0);
	BLOCK.lastIndex = 0;
	let out = '';
	let at = 0;
	for (const found of text.matchAll(BLOCK)) {
		out += prose(text.slice(at, found.index), at) + code(found[0], found.index);
		at = found.index + found[0].length;
	}
	return out + prose(text.slice(at), at);
}

export const recording = () => process.argv.includes('--record');

export const RATCHET_FELL = 'RATCHET FELL';

/** @param {string} gate
 * @param {string} key
 * @param {number} now
 * @param {{ what: string, instead?: string, offenders?: string[], script?: string }} options
 * @returns {Promise<string | null>}
 */
export async function ratchet(
	gate,
	key,
	now,
	{ what, instead = '', offenders = [], script = `check_${gate.replaceAll('-', '_')}.js` }
) {
	const all = JSON.parse(await readFile(BASELINES, 'utf8'));
	const mine = all[gate] ?? {};
	const allowed = mine[key];

	if (allowed === undefined) {
		return `${gate}.${key}: nothing recorded in scripts/gate-baselines.json. Add ${now}.`;
	}

	if (now > allowed) {
		const list =
			offenders.length > 0
				? `\n    Where they are now:\n${offenders.map((one) => `      ${one}`).join('\n')}`
				: '';
		return `${gate}.${key}: ${now} of ${what}, and the recorded number is ${allowed}.\n    ${instead}${list}`;
	}

	if (now < allowed) {
		if (recording()) {
			all[gate] = { ...mine, [key]: now };
			await writeFile(BASELINES, `${JSON.stringify(all, null, '\t')}\n`, 'utf8');
			console.log(
				`${gate}.${key}: down to ${now} from ${allowed}, recorded in scripts/gate-baselines.json.`
			);
			return null;
		}
		return (
			`${RATCHET_FELL} ${gate}.${key}: down to ${now} from ${allowed}. Record it, so the progress\n` +
			`    cannot be given back: node scripts/${script} --record\n` +
			`    (the pre-commit hook does this for you; stage scripts/gate-baselines.json and commit again).`
		);
	}
	return null;
}

/** @param {string} gate
 * @returns {Promise<Record<string, number>>}
 */
export async function recorded(gate) {
	return JSON.parse(await readFile(BASELINES, 'utf8'))[gate] ?? {};
}
