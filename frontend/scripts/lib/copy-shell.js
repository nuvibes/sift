import { join } from 'node:path';

import { hasWords, sentenceShaped } from './copy-shape.js';
import { FRONTEND, everyFile } from './tree.js';

/** @typedef {import('./copy.js').CopyString} CopyString */

const REPO = join(FRONTEND, '..');

const INSTALLER_WORDS = /_(?:TEXT(?:_TOP|_DESTINATION)?|TITLE)\b/;

const INSTALLER_STRING = /"((?:[^"$]|\$\\?.?)*)"/g;

const INSTALLER_BREAK = /(?:\$\\[rn])+/g;
const INSTALLER_VALUE = /\$\{\w+\}|\$\w+/g;

const MANIFEST_WORDS = /^\s*"(name|short_name|description|label)":\s*"([^"]*)"/;

/** @param {string} source @returns {CopyString[]} */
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

/** @param {string} source @returns {CopyString[]} */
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

/** @returns {Promise<{ path: string, where: string }[]>} */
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
