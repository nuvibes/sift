/* Open in Explorer: one file shown in its folder, by its id, only just after a press. */

import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

/* Whether a share answers is the network's question; here the test says. */
const shareAnswers = vi.hoisted(() => ({ reached: new Set<string>() }));
vi.mock('./assets', async (importOriginal) => {
	const real = await importOriginal<typeof import('./assets')>();
	return {
		...real,
		reachedHere: vi.fn(async (file: { shared_path?: string | null }) => {
			const named = file.shared_path ?? '';
			if (named.startsWith('\\\\')) return shareAnswers.reached.has(named) ? named : null;
			return real.reachedHere(file as Parameters<typeof real.reachedHere>[0]);
		})
	};
});

import {
	fetchAnswers,
	fetched,
	ipcRenderer,
	reply,
	resetElectronStub,
	revealed,
	sender
} from '../test/electron-stub';
import { reachedHere } from './assets';
import { SHOW_FILE } from './channels';
import { notePress } from './gesture';
import type { Reach } from './origins';
import { shareBook } from './shareask';
import { registerVerbs, verbsFor } from './verbs';

const HERE = 'http://127.0.0.1:5171';
const AWAY = 'http://192.168.1.30:5171';
const SHARE = '\\\\nas\\media\\clips\\holiday.mp4';

const reachOf = (url: string): Reach | null =>
	url.startsWith(HERE) ? 'local' : url.startsWith(AWAY) ? 'remote' : null;

let temp: string;

beforeEach(() => {
	resetElectronStub();
	shareAnswers.reached.clear();
	temp = fs.mkdtempSync(path.join(os.tmpdir(), 'sift-showfile-'));
	/* The share was allowed for that server before; the asking has tests of its own. */
	registerVerbs(reachOf, {
		shares: shareBook(
			() => [{ origin: AWAY, share: '\\\\nas\\media' }],
			() => undefined
		)
	});
});

afterEach(() => {
	fs.rmSync(temp, { recursive: true, force: true });
});

function at(url: string): void {
	sender.senderFrame = { url: `${url}/browse`, parent: null };
}

async function show(assetId: unknown = 'A1', pressed = true): Promise<unknown> {
	if (pressed) notePress(sender.sender as object);
	return ipcRenderer.invoke(SHOW_FILE, assetId);
}

describe('on the computer running Sift', () => {
	it('shows the file in its folder, asking the page-s own server where it is', async () => {
		const file = path.join(temp, 'holiday.mp4');
		fs.writeFileSync(file, 'data');
		fetchAnswers.push(reply({ path: file, shared_path: null }));

		expect(await show()).toBe('shown');
		expect(revealed).toEqual([file]);
		expect(fetched).toEqual([`${HERE}/api/assets/A1/where`]);
	});

	it('does nothing without a real press', async () => {
		fetchAnswers.push(reply({ path: temp, shared_path: null }));

		expect(await show('A1', false)).toBe('unavailable');
		expect(fetched).toEqual([]);
		expect(revealed).toEqual([]);
	});

	it('says so for a file not where it was, a folder, or a drive not connected', async () => {
		fetchAnswers.push(reply({ path: path.join(temp, 'gone.mp4'), shared_path: null }));
		expect(await show()).toBe('missing');
		fetchAnswers.push(reply({ path: temp, shared_path: null }));
		expect(await show()).toBe('missing');
		fetchAnswers.push(reply({ detail: 'Not found.' }, { ok: false, status: 404 }));
		expect(await show()).toBe('missing');
		expect(revealed).toEqual([]);
	});

	it('refuses an answer of the wrong shape, a refusal, and a missing id', async () => {
		fetchAnswers.push(reply({ path: 42, shared_path: null }));
		expect(await show()).toBe('unavailable');
		fetchAnswers.push(reply({ detail: 'Admins only.' }, { ok: false, status: 403 }));
		expect(await show()).toBe('unavailable');
		fetchAnswers.push(new Error('offline'));
		expect(await show()).toBe('unavailable');
		expect(await show('')).toBe('unavailable');
		expect(await show(7)).toBe('unavailable');
		expect(revealed).toEqual([]);
	});

	it('refuses a trusted page whose address has no origin, and asks nobody', async () => {
		registerVerbs(() => 'local');
		sender.senderFrame = { url: 'not an address', parent: null };

		expect(await show()).toBe('unavailable');
		expect(fetched).toEqual([]);
	});

	it('refuses a page that has been navigated somewhere else', async () => {
		at('https://example.com');
		fetchAnswers.push(reply({ path: temp, shared_path: null }));

		expect(await show()).toBe('unavailable');
		expect(fetched).toEqual([]);
	});
});

describe('in a window on a Sift on another computer', () => {
	beforeEach(() => at(AWAY));

	it('is offered there, as the share is the one way to such a file', () => {
		expect(verbsFor('remote')).toContain(SHOW_FILE);
		expect(verbsFor('local')).toContain(SHOW_FILE);
	});

	it('shows a file on a share of the home network that this computer reaches', async () => {
		shareAnswers.reached.add(SHARE);
		fetchAnswers.push(reply({ path: null, shared_path: SHARE }));

		expect(await show()).toBe('shown');
		expect(revealed).toEqual([SHARE]);
		expect(fetched).toEqual([`${AWAY}/api/assets/A1/where`]);
	});

	it('never looks at a path the other computer names on its own disk', async () => {
		const file = path.join(temp, 'holiday.mp4');
		fs.writeFileSync(file, 'data');
		fetchAnswers.push(reply({ path: file, shared_path: null }));

		expect(await show()).toBe('elsewhere');
		expect(revealed).toEqual([]);
	});

	it('shows the share and never asks this disk when the other computer names both', async () => {
		const file = path.join(temp, 'holiday.mp4');
		fs.writeFileSync(file, 'data');
		shareAnswers.reached.add(SHARE);
		vi.mocked(reachedHere).mockClear();
		fetchAnswers.push(reply({ path: file, shared_path: SHARE }));

		expect(await show()).toBe('shown');
		expect(revealed).toEqual([SHARE]);
		const looked = vi.mocked(reachedHere).mock.calls.map(([asked]) => asked.shared_path);
		expect(looked).toEqual([SHARE]);
	});

	it('refuses such a share even where somebody here allowed it', async () => {
		const host = 'example.com';
		const refused = ['\\\\nas\\admin$\\holiday.mp4', `\\\\${host}\\media\\a.mp4`];
		registerVerbs(reachOf, {
			shares: shareBook(
				() => [
					{ origin: AWAY, share: '\\\\nas\\admin$' },
					{ origin: AWAY, share: `\\\\${host}\\media` }
				],
				() => undefined
			)
		});
		for (const named of refused) {
			shareAnswers.reached.add(named);
			fetchAnswers.push(reply({ path: null, shared_path: named }));
			expect(await show()).toBe('elsewhere');
		}
		expect(revealed).toEqual([]);
	});

	it('says the file is elsewhere for a share it may not use or cannot reach', async () => {
		/* Reachable, but an administrative share and a host off the home network are never used. */
		const refused = ['\\\\nas\\admin$\\holiday.mp4', `\\\\${'example.com'}\\media\\a.mp4`];
		for (const named of refused) shareAnswers.reached.add(named);
		for (const named of [...refused, SHARE]) {
			fetchAnswers.push(reply({ path: null, shared_path: named }));
			expect(await show()).toBe('elsewhere');
		}
		expect(revealed).toEqual([]);
	});
});
