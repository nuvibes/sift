import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const engine = vi.hoisted(() => ({ answer: null as { version: string; fixed: boolean } | null }));
vi.mock('$lib/shell/health', () => ({ sqliteEngine: async () => engine.answer }));

import DatabaseEngine from './DatabaseEngine.svelte';

let host: HTMLElement;
let drawn: ReturnType<typeof mount> | null = null;

async function draw(): Promise<string> {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(DatabaseEngine, { target: host });
	flushSync();
	for (let turn = 0; turn < 3; turn += 1) await tick();
	flushSync();
	return (host.textContent ?? '').replace(/\s+/g, ' ');
}

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
});

describe('the database engine on Updates', () => {
	it('names the SQLite and says plainly when it has the fault', async () => {
		engine.answer = { version: '3.50.4', fixed: false };
		const said = await draw();
		expect(said).toContain('Database engine');
		expect(said).toContain('SQLite 3.50.4');
		expect(said).toContain('Update Sift to fix this.');
	});

	it('says the fix is there when it is', async () => {
		engine.answer = { version: '3.51.3', fixed: true };
		expect(await draw()).toContain(
			"Sift's version of SQLite includes a fix for a rare bug that could damage a library"
		);
	});

	it('draws nothing for anyone the reading is not given to', async () => {
		engine.answer = null;
		expect(await draw()).toBe('');
	});
});
