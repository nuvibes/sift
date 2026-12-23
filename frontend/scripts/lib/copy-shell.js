// The words a person reads outside the client's own code: the installer's pages and the names and
// descriptions a manifest carries. `copyIn` in `copy.js` reads them, as it does every file.

import { join } from 'node:path';

import { hasWords, sentenceShaped } from './copy-shape.js';
import { FRONTEND, everyFile } from './tree.js';

/** @typedef {import('./copy.js').CopyString} CopyString */

const REPO = join(FRONTEND, '..');

/** A setting or a macro whose every quoted string is words, however short. */
const INSTALLER_WORDS = /_(?:TEXT(?:_TOP|_DESTINATION)?|TITLE)\b/;

/** A quoted string of the installer's language, in which `$\"` is a quote mark. */
const INSTALLER_STRING = /"((?:[^"$]|\$\\?.?)*)"/g;

/** A line break as the installer writes one, and a value it puts in: `$siftDataDir`, `${BEFORE}`. */
const INSTALLER_BREAK = /(?:\$\\[rn])+/g;
const INSTALLER_VALUE = /\$\{\w+\}|\$\w+/g;

/** The manifest fields a person reads. */
const MANIFEST_WORDS = /^\s*"(name|short_name|description|label)":\s*"([^"]*)"/;

/** The installer's and the uninstaller's words. @param {string} source @returns {CopyString[]} */
export function copyInInstaller(source) {
	/** @type {CopyString[]} */
	const found = [];
	for (const [at, line] of source.split('\n').entries()) {
		if (/^\s*;/.test(line)) continue;
		for (const [, written] of line.matchAll(INSTALLER_STRING)) {
			const text = written.replace(INSTALLER_BREAK, ' ').replace(INSTALLER_VALUE, ' ').trim();
			if (INSTALLER_WORDS.test(line) ? hasWords(text) : sentenceShaped(text))
				found.push({ line: at + 1, text, kind: 'installer', control: false });
		}
	}
	return found;
}

/** A manifest's names, but never a package's identifier. @param {string} source @returns {CopyString[]} */
export function copyInManifest(source) {
	/** @type {CopyString[]} */
	const found = [];
	for (const [at, line] of source.split('\n').entries()) {
		const [, field, text] = MANIFEST_WORDS.exec(line) ?? [];
		if (text && /^[A-Z]/.test(text))
			found.push({ line: at + 1, text, kind: `manifest:${field}`, control: false });
	}
	return found;
}

/** Every file outside the client with words in it. @returns {Promise<{ path: string, where: string }[]>} */
export async function shellFiles() {
	const paths = [
		...(await everyFile(join(REPO, 'desktop', 'src'), ['.ts'])),
		join(REPO, 'desktop', 'installer', 'installer.nsh'),
		join(REPO, 'desktop', 'package.json'),
		join(FRONTEND, 'static', 'manifest.webmanifest')
	];
	return paths.map((path) => ({
		path,
		where: path.slice(REPO.length + 1).replaceAll('\\', '/')
	}));
}
