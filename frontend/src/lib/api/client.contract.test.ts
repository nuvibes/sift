import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it, expectTypeOf } from 'vitest';

import type { AddressOf, Answer, Given } from './by-address';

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

	it('refuses an address the server does not answer, and a verb it does not take there', () => {
		expectTypeOf<'/people'>().toExtend<AddressOf<'get'>>();
		expectTypeOf<'/people/p1/cover'>().toExtend<AddressOf<'put'>>();
		expectTypeOf<'/peoples'>().not.toExtend<AddressOf<'get'>>();
		expectTypeOf<'/people/p1/cover'>().not.toExtend<AddressOf<'patch'>>();
	});

	it('refuses a field the answer does not hold, a body without what is asked, a filter of no such name', () => {
		expectTypeOf<Answer<'get', '/people'>>().toHaveProperty('total');
		expectTypeOf<Answer<'get', '/people'>>().not.toHaveProperty('totals');
		expectTypeOf<{ body: { name: string } }>().toExtend<Given<'post', '/tags'>>();
		expectTypeOf<{ body: { named: string } }>().not.toExtend<Given<'post', '/tags'>>();
		expectTypeOf<{ query: { left_out: string } }>().toExtend<Given<'get', '/assets'>>();
		expectTypeOf<{ query: { leftout: string } }>().not.toExtend<Given<'get', '/assets'>>();
	});

	it('tells an address from a longer one that begins the same', () => {
		expectTypeOf<Answer<'get', `/people/${string}`>>().toHaveProperty('name');
		expectTypeOf<Answer<'get', '/people/facets'>>().toHaveProperty('values');
	});

	it('is the only way to ask', () => {
		expect(CLIENT).not.toMatch(/export async function request\b/);
	});

	it('leaves no address carrying its own query string', () => {
		const appending = files
			.filter((file) => /api\.\w+(<[^(]*>)?\(\s*[`'"][^`'"]*\?[^`'"]*[`'"]/.test(file.source))
			.map((file) => file.where);

		expect(appending).toEqual([]);
	});
});
