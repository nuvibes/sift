import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it, vi } from 'vitest';

const HERE = dirname(fileURLToPath(import.meta.url));
const SOURCE = resolve(HERE, '..', '..');
const REPO = resolve(SOURCE, '..', '..');

const READERS = ['frontend/src', 'frontend/e2e', 'frontend/scripts', 'tests'];

const READ_BY_THE_FRAMEWORK: Record<string, string> = {
	'routes/+layout.ts:ssr': 'SvelteKit reads it to know this app is not rendered on a server',
	'routes/+layout.ts:prerender': 'SvelteKit reads it to know the pages are built ahead of time'
};

function everyFile(dir: string, extensions: string[]): string[] {
	const found: string[] = [];
	for (const entry of readdirSync(dir)) {
		if (entry === 'node_modules' || entry === '.svelte-kit') continue;
		const path = join(dir, entry);
		if (statSync(path).isDirectory()) found.push(...everyFile(path, extensions));
		else if (extensions.some((extension) => entry.endsWith(extension))) found.push(path);
	}
	return found;
}

const GALLERY = 'frontend/src/routes/design/';

const scanned = READERS.flatMap((where) =>
	everyFile(join(REPO, where), ['.ts', '.svelte', '.js', '.mjs', '.py']).map((path) => ({
		where: relative(REPO, path).split('\\').join('/'),
		source: readFileSync(path, 'utf8')
	}))
);
const SELF = relative(REPO, fileURLToPath(import.meta.url))
	.split('\\')
	.join('/');
const everywhere = scanned.filter((file) => !file.where.startsWith(GALLERY) && file.where !== SELF);
const gallery = scanned.filter((file) => file.where.startsWith(GALLERY));

const READ_BY_THE_GALLERY: Record<string, string> = {
	'lib/design/entry.ts:DesignCategory': 'the gallery groups its specimens by the category declared',
	'lib/design/fixtures.svelte.ts:EDITABLE':
		'the gallery opens the edit dialog on this stand-in file',
	'lib/design/fixtures.svelte.ts:SHARING': 'the gallery opens its share and reach dialogs on this'
};

const ours = everywhere.filter(
	(file) =>
		file.where.startsWith('frontend/src/') &&
		file.where.endsWith('.ts') &&
		!file.where.endsWith('schema.d.ts') &&
		!file.where.endsWith('fontkit.d.ts')
);

const DECLARED =
	/(?:^|\n)export\s+(?:async\s+)?(?:const|let|function|class|interface|type|enum)\s+(\w+)/g;

vi.setConfig({ testTimeout: 30_000 });

describe('nothing is marked shareable that nobody shares', () => {
	it('surveys the interface and everything that reads it', () => {
		expect(ours.length).toBeGreaterThan(100);
		expect(everywhere.length).toBeGreaterThan(ours.length);
		expect(everywhere.some((file) => file.where.startsWith('tests/'))).toBe(true);
	});

	it('finds a reader for every exported name', () => {
		const unread: string[] = [];
		for (const file of ours) {
			for (const [, name] of file.source.matchAll(DECLARED)) {
				const key = `${file.where.slice('frontend/src/'.length)}:${name}`;
				if (READ_BY_THE_FRAMEWORK[key] || READ_BY_THE_GALLERY[key]) continue;
				const read = everywhere.some(
					(other) => other.where !== file.where && new RegExp(`\\b${name}\\b`).test(other.source)
				);
				if (!read) unread.push(key);
			}
		}

		expect(unread).toEqual([]);
	});

	it('names a reason against every exception', () => {
		for (const [key, reason] of Object.entries({
			...READ_BY_THE_FRAMEWORK,
			...READ_BY_THE_GALLERY
		})) {
			expect(reason.length, key).toBeGreaterThan(20);
			const [where, name] = key.split(':');
			const file = ours.find((one) => one.where === `frontend/src/${where}`);
			expect(file?.source, key).toMatch(
				new RegExp(
					`export\\s+(?:async\\s+)?(?:const|let|function|class|interface|type|enum)\\s+${name}\\b`
				)
			);
		}
		const readHere = Object.keys(READ_BY_THE_GALLERY).filter((key) => {
			const [where, name] = key.split(':');
			return everywhere.some(
				(other) =>
					other.where !== `frontend/src/${where}` && new RegExp(`\\b${name}\\b`).test(other.source)
			);
		});
		expect(readHere).toEqual([]);
	});

	it.skipIf(gallery.length === 0)('each name excused for the gallery is one it reads', () => {
		const unread = Object.keys(READ_BY_THE_GALLERY).filter((key) => {
			const name = key.split(':')[1];
			return !gallery.some((file) => new RegExp(`\\b${name}\\b`).test(file.source));
		});
		expect(unread).toEqual([]);
	});
});
