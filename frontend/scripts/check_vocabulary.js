#!/usr/bin/env node

import { readFile, writeFile } from 'node:fs/promises';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';

import { copyIn, readRowsOf, submenuCalls } from './lib/copy.js';
import { shellFiles } from './lib/copy-shell.js';
import {
	BASELINES,
	RATCHET_FELL,
	SOURCE,
	everyFile,
	fromSource,
	recording,
	withoutComments
} from './lib/tree.js';
import {
	CHECKS,
	HELD_AT_ZERO,
	isBusyLabel,
	isReportLabel,
	labelShaped,
	loadVocabulary,
	notSentenceCase,
	offences,
	rawCounts,
	rowFaults,
	rowKind,
	startsWithAVerb,
	verbInstead
} from './lib/vocabulary.js';

const ROW_LEVELS = /** @type {Record<string, string>} */ (
	/** @type {any} */ (loadVocabulary()).row_shape.levels
);

const GATE = 'vocabulary';

/** @typedef {{
 *   check: string,
 *   file: string,
 *   line: number,
 *   found: string,
 *   instead: string,
 *   text: string
 * }} Offence
 */

/** @typedef {Record<string, number>} PerFile A count per file under `src`. */
const ALL_CHECKS = [
	...CHECKS.filter((check) => check !== 'wrong_words'),
	'row_errors',
	'row_warnings'
];
const HELD = [...HELD_AT_ZERO, 'raw_count', 'wrong_words', 'title_case', 'verbs'];
const COUNTED = [...CHECKS, ...HELD_AT_ZERO];
const REPORTED = [...ALL_CHECKS, ...HELD];

const GALLERY = 'routes/design/';

/** @param {string} where
 */
const skipped = (where) =>
	/\.test\.|\.d\.ts$|(?:Harness|Probe)\.svelte$/.test(where) || where.startsWith(GALLERY);

/** @type {Record<string, string[]>} */
const NEVER_SHOWN = {
	'desktop/src/facts.ts': ['as set in Settings', 'held off for this start', 'none beside Sift'],
	'desktop/src/door.ts': ['no account']
};

/** @param {string} where
 */
const allNames = (where) => where === 'lib/people/countries.ts';

/** @param {string} text
 */
export const notCased = (text) =>
	/^\S+(?: \+ \S+(?: arrow)?)+$/.test(text.trim()) ||
	/^[A-Z][a-z]+-[A-Z][A-Za-z]+(?:\s|$)/.test(text.trim()) ||
	/^# /.test(text.trim());

/** @returns {Promise<{
 *   counts: Record<string, PerFile>,
 *   where: Offence[],
 *   unreadable: string[],
 *   strings: number,
 *   files: number
 * }>}
 */
export async function readTree() {
	/** @type {Record<string, PerFile>} */
	const counts = Object.fromEntries(REPORTED.map((check) => [check, {}]));
	/** @type {Offence[]} */
	const where = [];
	/** @type {string[]} */
	const unreadable = [];
	let strings = 0;
	let files = 0;
	const paths = await everyFile(SOURCE, ['.svelte', '.ts']);
	const outside = await shellFiles();
	const builders = new Set();
	for (const path of paths) {
		for (const call of submenuCalls(await readFile(path, 'utf8'))) {
			if (startsWithAVerb(call.parent, fromSource(path))) builders.add(call.name);
		}
	}
	readRowsOf(builders);
	for (const { path, where: file } of [
		...paths.map((one) => ({ path: one, where: fromSource(one) })),
		...outside
	]) {
		if (skipped(file)) continue;
		const source = await readFile(path, 'utf8');
		const plain = withoutComments(source, { markup: path.endsWith('.svelte') });
		for (const raw of rawCounts(plain)) {
			counts.raw_count[file] = (counts.raw_count[file] ?? 0) + 1;
			where.push({
				check: 'raw_count',
				file,
				line: plain.slice(0, raw.offset).split('\n').length,
				found: raw.found,
				instead:
					'counted(...) from $lib/entity/entity-counts, the one formatter that groups a count',
				text: raw.found
			});
		}
		const copy = copyIn(source, file, (specifier) => {
			try {
				return readFileSync(resolve(dirname(path), `${specifier}.ts`), 'utf8');
			} catch {
				return null;
			}
		}).filter((one) => !NEVER_SHOWN[file]?.includes(one.text));
		files += 1;
		for (const one of copy) {
			if (one.kind === 'unreadable') {
				unreadable.push(`${file}: ${one.text}`);
				continue;
			}
			strings += 1;
			for (const check of COUNTED) {
				for (const hit of offences(check, one.text, file)) {
					counts[check][file] = (counts[check][file] ?? 0) + 1;
					where.push({
						check,
						file,
						line: one.line,
						found: hit.found,
						instead: hit.instead,
						text: one.text
					});
				}
			}
			if (
				one.control &&
				!/^\s/.test(one.text) &&
				!isBusyLabel(one.text) &&
				!isReportLabel(one.text) &&
				!startsWithAVerb(one.text, file)
			) {
				counts.verbs[file] = (counts.verbs[file] ?? 0) + 1;
				const found = one.text.trim().split(/\s+/)[0] ?? '';
				where.push({
					check: 'verbs',
					file,
					line: one.line,
					found,
					instead: verbInstead(one.text),
					text: one.text
				});
			}
			const row = rowKind(file, one.kind, one.control);
			for (const fault of row ? rowFaults(row, one.text) : []) {
				const level = ROW_LEVELS[fault];
				if (level === 'suggestion') continue;
				const check = level === 'error' ? 'row_errors' : 'row_warnings';
				counts[check][file] = (counts[check][file] ?? 0) + 1;
				where.push({
					check,
					file,
					line: one.line,
					found: fault,
					instead: `a settings ${row} as row_shape in vocabulary.json says`,
					text: one.text
				});
			}
			const shouted =
				allNames(file) || notCased(one.text) || !labelShaped(one.text)
					? []
					: notSentenceCase(one.text);
			if (shouted.length > 0) {
				counts.title_case[file] = (counts.title_case[file] ?? 0) + 1;
				where.push({
					check: 'title_case',
					file,
					line: one.line,
					found: shouted.join(' '),
					instead: 'sentence case: a capital only at the start and on a name in vocabulary.json',
					text: one.text
				});
			}
		}
	}
	return { counts, where, unreadable, strings, files };
}

/** @param {PerFile} now
 * @param {PerFile} recorded
 * @returns {{ rose: string[], fell: string[] }}
 */
export function compare(now, recorded) {
	const rose = [];
	const fell = [];
	for (const file of [...new Set([...Object.keys(now), ...Object.keys(recorded)])].sort()) {
		const today = now[file] ?? 0;
		const allowed = recorded[file] ?? 0;
		if (today > allowed) rose.push(`${file}: ${today}, recorded ${allowed}`);
		else if (today < allowed) fell.push(`${file}: ${today}, recorded ${allowed}`);
	}
	return { rose, fell };
}

/** @param {Offence[]} where
 * @param {Record<string, PerFile>} recorded
 * @returns {string[]}
 */
export function heldAtZero(where, recorded) {
	const complaints = [];
	for (const check of HELD) {
		if (recorded[check] !== undefined) {
			complaints.push(
				`${GATE}.${check}: is held at zero and is never recorded; delete its entry under "${GATE}" in scripts/gate-baselines.json.`
			);
		}
		const found = where.filter((one) => one.check === check);
		if (found.length > 0) {
			const lines = found.map(
				(one) =>
					`      ${one.file}:${one.line}  "${one.found}" -> ${one.instead}\n          ${one.text.trim().slice(0, 100)}`
			);
			complaints.push(
				`${GATE}.${check}: held at zero, and ${found.length} came back.\n${lines.slice(0, 40).join('\n')}`
			);
		}
	}
	return complaints;
}

async function main() {
	const { counts, where, unreadable, strings, files } = await readTree();
	if (unreadable.length > 0) {
		console.error(
			`vocabulary: a file the reader could not parse is a file nobody checked:\n  ${unreadable.join('\n  ')}`
		);
		process.exit(1);
	}
	if (strings < 3000 || files < 300) {
		console.error(
			`vocabulary: read only ${strings} strings in ${files} files, which cannot be right.`
		);
		process.exit(1);
	}

	const all = JSON.parse(await readFile(BASELINES, 'utf8'));
	const held = heldAtZero(where, all[GATE] ?? {});
	if (held.length > 0) {
		console.error(
			`${held.join('\n\n')}\n\nUse the agreed word: tests/gates/data/vocabulary.json says which.`
		);
		process.exit(1);
	}
	if (all[GATE] === undefined) {
		if (!recording()) {
			console.error(
				`${GATE}: nothing recorded in scripts/gate-baselines.json. Run: node scripts/check_vocabulary.js --record`
			);
			process.exit(1);
		}
		all[GATE] = Object.fromEntries(ALL_CHECKS.map((check) => [check, sortedCounts(counts[check])]));
		await writeFile(BASELINES, `${JSON.stringify(all, null, '\t')}\n`, 'utf8');
		console.log(`${GATE}: first baseline recorded in scripts/gate-baselines.json.`);
		return;
	}
	const recorded = all[GATE];
	const complaints = [];
	/** @type {[string, string[]][]} */
	const fallen = [];
	for (const check of ALL_CHECKS) {
		const { rose, fell } = compare(counts[check], recorded[check] ?? {});
		if (rose.length > 0) {
			const risen = new Set(rose.map((line) => line.split(':')[0]));
			const lines = where
				.filter((one) => one.check === check && risen.has(one.file))
				.map(
					(one) =>
						`      ${one.file}:${one.line}  "${one.found}" -> ${one.instead}\n          ${one.text.trim().slice(0, 100)}`
				);
			complaints.push(
				`${GATE}.${check}: a file says more of it than was recorded.\n    ${rose.join('\n    ')}\n${lines.slice(0, 40).join('\n')}`
			);
		}
		if (fell.length > 0) fallen.push([check, fell]);
	}

	if (complaints.length > 0) {
		console.error(
			`${complaints.join('\n\n')}\n\nUse the agreed word: tests/gates/data/vocabulary.json says which.`
		);
		process.exit(1);
	}
	if (fallen.length > 0) {
		if (!recording()) {
			console.error(
				`${RATCHET_FELL} ${GATE}: ${fallen.map(([check, fell]) => `${check} (${fell.length} files)`).join(', ')} fell. ` +
					'Record it, so the progress cannot be given back: node scripts/check_vocabulary.js --record\n' +
					'    (the pre-commit hook does this for you; stage scripts/gate-baselines.json and commit again).'
			);
			process.exit(1);
		}
		const fresh = JSON.parse(await readFile(BASELINES, 'utf8'));
		fresh[GATE] = Object.fromEntries(
			ALL_CHECKS.map((check) => [check, sortedCounts(counts[check])])
		);
		await writeFile(BASELINES, `${JSON.stringify(fresh, null, '\t')}\n`, 'utf8');
		console.log(`${GATE}: recorded the fall in scripts/gate-baselines.json.`);
	}
	const totals = REPORTED.map(
		(check) => `${check} ${Object.values(counts[check]).reduce((a, b) => a + b, 0)}`
	);
	console.log(`vocabulary: ${strings} strings in ${files} files; ${totals.join(', ')}`);
}

/** @param {PerFile} per */
const sortedCounts = (per) =>
	Object.fromEntries(Object.entries(per).sort(([a], [b]) => a.localeCompare(b)));

if (process.argv.includes('--survey')) {
	const { counts, strings, files, unreadable } = await readTree();
	console.log(
		JSON.stringify(
			{
				strings,
				files,
				unreadable,
				vocabulary: Object.fromEntries(REPORTED.map((c) => [c, sortedCounts(counts[c])]))
			},
			null,
			'\t'
		)
	);
} else if (process.argv[1] && process.argv[1].endsWith('check_vocabulary.js')) {
	await main();
}
