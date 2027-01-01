import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const HERE = dirname(fileURLToPath(import.meta.url));

const MAIN_ONLY = ['ipcMain', 'BrowserWindow', 'app', 'dialog', 'shell', 'session', 'Menu', 'Tray'];

const ALLOWED_FROM_ELECTRON = ['contextBridge', 'ipcRenderer'];

function source(module: string): string {
	return readFileSync(join(HERE, `${module}.ts`), 'utf8');
}

function localImports(text: string): string[] {
	return [...text.matchAll(/from\s+'\.\/([\w-]+)'/g)].map((match) => match[1] as string);
}

function electronImports(text: string): string[] {
	const line = /import\s+\{([^}]+)\}\s+from\s+'electron'/.exec(text);
	return line === null
		? []
		: (line[1] as string)
				.split(',')
				.map((one) => one.trim())
				.filter(Boolean);
}

describe('the preload', () => {
	it('asks electron only for what a sandboxed preload has', () => {
		const asked = electronImports(source('preload'));

		expect(asked.length).toBeGreaterThan(0);
		for (const one of asked) expect(ALLOWED_FROM_ELECTRON).toContain(one);
	});

	it('imports none of the application own modules', () => {
		expect(localImports(source('preload'))).toEqual([]);
	});

	it('gives every shared constant the same value the main process uses', () => {
		const declared = (text: string, prefix: string): Map<string, string> =>
			new Map(
				[...text.matchAll(new RegExp(`${prefix}const (\\w+) = '([^']+)'`, 'g'))].map((match) => [
					match[1] as string,
					match[2] as string
				])
			);

		const inPreload = declared(source('preload'), '');
		const inChannels = declared(source('channels'), 'export ');

		const shared = [...inPreload.keys()].filter((name) => inChannels.has(name));
		expect(shared.length).toBeGreaterThanOrEqual(5);
		for (const name of shared) expect(inPreload.get(name)).toBe(inChannels.get(name));
	});

	it('exposes every channel the main process answers', () => {
		const channels = [...source('channels').matchAll(/export const (\w+) = 'sift:[^']+'/g)].map(
			(match) => match[1] as string
		);
		const preload = source('preload');

		for (const name of channels) expect(preload).toContain(`const ${name} = `);
	});

	it('would catch a module that reached the main process', () => {
		const asked = electronImports(source('verbs'));

		expect(asked.some((one) => MAIN_ONLY.includes(one))).toBe(true);
	});
});
