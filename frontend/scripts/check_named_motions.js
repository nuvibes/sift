#!/usr/bin/env node

import { readFile } from 'node:fs/promises';
import { join } from 'node:path';

import { everySvelteFile, fromSource, SOURCE, withoutComments } from './lib/tree.js';

const GLOBAL_CSS = join(SOURCE, 'app.css');

const KEYWORDS = new Set([
	'none',
	'initial',
	'inherit',
	'unset',
	'revert',
	'revert-layer',
	'linear',
	'ease',
	'ease-in',
	'ease-out',
	'ease-in-out',
	'step-start',
	'step-end',
	'infinite',
	'normal',
	'reverse',
	'alternate',
	'alternate-reverse',
	'forwards',
	'backwards',
	'both',
	'running',
	'paused',
	'auto'
]);

/** @param {string} path
 * @param {string} code
 */
export function stylesOf(path, code) {
	if (!path.endsWith('.svelte')) return code;
	return [...code.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((found) => found[1]).join('\n');
}

/** @param {string} styles
 */
export function declared(styles) {
	return new Set([...styles.matchAll(/@keyframes\s+([\w-]+)/g)].map((found) => found[1]));
}

/** @param {string} styles
 * @returns {string[]}
 */
export function named(styles) {
	const names = [];
	for (const found of styles.matchAll(/(?:^|[\s;{])animation(-name)?\s*:\s*([^;}]*)/g)) {
		const value = found[2].replace(/[\w-]*\((?:[^()]|\([^()]*\))*\)/g, ' ');
		for (const one of value.split(',')) {
			for (const word of one.trim().split(/\s+/)) {
				if (!word || KEYWORDS.has(word) || /^-?[\d.]/.test(word) || word.startsWith('!')) continue;
				names.push(word);
			}
		}
	}
	return names;
}

/** @param {{ where: string, styles: string }[]} sheets every stylesheet, comments already blanked
 * @param {string} global the stylesheet whose motions every file may name
 * @returns {string[]}
 */
export function unnamedMotions(sheets, global) {
	const everywhere = declared(global);
	const complaints = [];
	for (const { where, styles } of sheets) {
		const own = declared(styles);
		for (const name of named(styles)) {
			if (everywhere.has(name) || own.has(name)) continue;
			complaints.push(`${where}: animates \`${name}\`, and no @keyframes declares it.`);
		}
	}
	return complaints;
}

async function main() {
	const global = withoutComments(await readFile(GLOBAL_CSS, 'utf8'));
	const paths = [GLOBAL_CSS, ...(await everySvelteFile(SOURCE))];
	const sheets = [];
	for (const path of paths) {
		const code = withoutComments(await readFile(path, 'utf8'));
		sheets.push({
			where: path === GLOBAL_CSS ? 'app.css' : fromSource(path),
			styles: stylesOf(path, code)
		});
	}
	const motions = declared(global).size;

	if (motions < 3 || sheets.length < 200) {
		console.error(
			`\nnamed-motions: read ${motions} motions in app.css across ${sheets.length} files. That is too few to be right.\n`
		);
		process.exit(1);
	}

	const complaints = unnamedMotions(sheets, global);
	if (complaints.length > 0) {
		console.error(
			'\nAn animation naming a motion nobody declared runs nothing, and says nothing.\n'
		);
		for (const complaint of complaints) console.error(`  ${complaint}`);
		console.error(
			'\n  Name one of the motions app.css declares, or declare the new one there, beside the others.\n'
		);
		process.exit(1);
	}

	console.log(
		`named-motions: ${sheets.length} stylesheets; every animation names one of ${motions} motions`
	);
}

if (process.argv[1] && process.argv[1].endsWith('check_named_motions.js')) {
	await main();
}
