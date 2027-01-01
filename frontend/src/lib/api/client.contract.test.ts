import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const CLIENT = readFileSync(join(SOURCE, 'lib/api/client.ts'), 'utf8');

function everySourceFile(dir: string): string[] {
	const found: string[] = [];
	for (const entry of readdirSync(dir)) {
		if (entry === 'node_modules') continue;
		const path = join(dir, entry);
		if (statSync(path).isDirectory()) found.push(...everySourceFile(path));
		else if (entry.endsWith('.svelte') || entry.endsWith('.ts')) found.push(path);
	}
	return found;
}

const files = everySourceFile(SOURCE)
	.map((path) => ({
		where: relative(SOURCE, path).split('\\').join('/'),
		source: readFileSync(path, 'utf8')
	}))
	.filter((file) => file.where !== 'lib/api/schema.d.ts');

describe('the generated schema is read by something', () => {
	it('surveys the interface rather than an empty tree', () => {
		expect(files.length).toBeGreaterThan(100);
	});

	it('has an importer', () => {
		const readers = files
			.filter((file) => /from '(\$lib\/api|\.)\/schema'/.test(file.source))
			.map((file) => file.where);

		expect(readers).toContain('lib/api/client.ts');
	});
});

describe("the client's path is the generated type", () => {
	it('builds it from the generated paths and nothing else', () => {
		expect(CLIENT).toMatch(/import type \{ paths \} from '\.\/schema'/);
		expect(CLIENT).toMatch(/export type ApiPath = \w+<\w+<keyof paths>>/);
	});

	it('is what every verb takes', () => {
		for (const verb of ['get', 'post', 'put', 'patch', 'del']) {
			expect(CLIENT, `api.${verb}`).toMatch(new RegExp(`\\b${verb}: <T>\\(path: ApiPath[,)]`));
		}
		expect(CLIENT).toMatch(/postForFile: \(path: ApiPath[,)]/);
	});

	it('is what the one function behind them takes', () => {
		expect(CLIENT).toMatch(/export async function request<T>\(\s*method: string,\s*path: ApiPath,/);
	});

	it('leaves no address carrying its own query string', () => {
		const appending = files
			.filter((file) => /api\.\w+(<[^(]*>)?\(\s*[`'"][^`'"]*\?[^`'"]*[`'"]/.test(file.source))
			.map((file) => file.where);

		expect(appending).toEqual([]);
	});
});
