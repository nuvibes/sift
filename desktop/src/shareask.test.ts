/* A share a Sift on another computer names is asked about once, before anything touches it. */

import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const FAKE_ADDON = path.resolve(__dirname, '..', 'test', 'fake-drag-addon.cjs');
vi.mock('./paths', async (importOriginal) => ({
	...(await importOriginal<typeof import('./paths')>()),
	dragAddonFile: () => FAKE_ADDON
}));

/* The transfer runs in a second process in the application, and a test must never start one. */
vi.mock('./transfers', () => ({
	transfers: () => ({
		start: async (
			_url: string,
			_headers: Record<string, string>,
			at: { partial: string; finished: string }
		) => {
			fs.mkdirSync(path.dirname(at.finished), { recursive: true });
			fs.writeFileSync(at.finished, 'data');
			return at.finished;
		}
	})
}));

/* Whether a share answers is the network's question; here the test says, and counts the asking. */
const shareAnswers = vi.hoisted(() => ({ reached: new Set<string>(), touched: [] as string[] }));
vi.mock('./assets', async (importOriginal) => {
	const real = await importOriginal<typeof import('./assets')>();
	return {
		...real,
		reachedHere: vi.fn(async (file: { shared_path?: string | null }) => {
			const named = file.shared_path ?? '';
			if (named !== '') shareAnswers.touched.push(named);
			return shareAnswers.reached.has(named) ? named : null;
		})
	};
});

import {
	BrowserWindow,
	dialogAnswers,
	dialogCalls,
	dialogParents,
	fetchAnswers,
	ipcRenderer,
	paths,
	reply,
	resetElectronStub,
	revealed,
	sender
} from '../test/electron-stub';
import { SHOW_FILE, START_DRAG } from './channels';
import { notePress } from './gesture';
import type { Reach } from './origins';
import { shareBook, shareOf, withoutServer, type AllowedShare } from './shareask';
import { registerVerbs } from './verbs';

// eslint-disable-next-line @typescript-eslint/no-require-imports
const addon = require(FAKE_ADDON) as { calls: { verb: string; path?: string }[] };

const AWAY = 'http://192.168.1.30:5171';
const FILE = '\\\\nas\\Media\\clips\\holiday.mp4';
const SHARE = '\\\\nas\\media';
const YES = 1;
const NO = 0;

const reachOf = (url: string): Reach | null => (url.startsWith(AWAY) ? 'remote' : null);

let temp: string;
let saved: AllowedShare[];

beforeEach(() => {
	resetElectronStub();
	dialogAnswers.length = 0;
	dialogCalls.length = 0;
	shareAnswers.reached.clear();
	shareAnswers.touched.length = 0;
	addon.calls.length = 0;
	temp = fs.mkdtempSync(path.join(os.tmpdir(), 'sift-shareask-'));
	paths.temp = temp;
	saved = [];
	registerVerbs(reachOf, {
		shares: shareBook(
			() => saved,
			(next) => {
				saved = next;
			}
		)
	});
	sender.senderFrame = { url: `${AWAY}/browse`, parent: null };
});

afterEach(() => {
	fs.rmSync(temp, { recursive: true, force: true });
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 5; turn += 1) await new Promise((done) => setImmediate(done));
}

async function drag(assetId = 'A1'): Promise<unknown> {
	notePress(sender.sender as object);
	fetchAnswers.push(
		reply({ path: null, shared_path: FILE, filename: 'holiday.mp4', size_bytes: 4 })
	);
	const outcome = await ipcRenderer.invoke(START_DRAG, assetId);
	await settle();
	return outcome;
}

async function show(): Promise<unknown> {
	notePress(sender.sender as object);
	fetchAnswers.push(reply({ path: null, shared_path: FILE }));
	return ipcRenderer.invoke(SHOW_FILE, 'A1');
}

describe('the share a path is on', () => {
	it('is its host and share in lower case', () => {
		expect(shareOf(FILE)).toBe(SHARE);
		expect(shareOf('\\\\192.168.1.9\\Films\\a.mp4')).toBe('\\\\192.168.1.9\\films');
	});

	it.each([
		'C:\\Users\\someone\\a.mp4',
		'\\\\nas\\media',
		'\\\\nas\\me\ndia\\a.mp4',
		`\\\\nas\\${'m'.repeat(81)}\\a.mp4`,
		'\\\\na s\\media\\a.mp4'
	])('is none for a path that cannot be shown in a question: %j', (named) => {
		expect(shareOf(named)).toBeNull();
	});
});

describe('a drag from a Sift on another computer', () => {
	it('does not touch a share nobody allowed: the file is fetched, then the question is asked', async () => {
		shareAnswers.reached.add(FILE);
		dialogAnswers.push(NO);

		expect(await drag()).toBe('dragged');

		expect(shareAnswers.touched).toEqual([]);
		expect(addon.calls.at(-1)?.verb).toBe('startStreamedDrag');
		expect(dialogCalls).toHaveLength(1);
		expect(dialogCalls[0]?.message).toBe(`Open files straight from ${SHARE}?`);
		expect(dialogCalls[0]?.detail).toContain(AWAY);
		/* The safe answer is the default and the one Escape gives. */
		expect(dialogCalls[0]).toMatchObject({ defaultId: NO, cancelId: NO });
		expect(saved).toEqual([]);
	});

	it('does not ask again in the same run after a no, and still does not touch the share', async () => {
		shareAnswers.reached.add(FILE);
		dialogAnswers.push(NO);
		await drag();
		await drag();

		expect(dialogCalls).toHaveLength(1);
		expect(shareAnswers.touched).toEqual([]);
	});

	it('never touches an allowed share that is administrative or off the home network', async () => {
		const host = 'example.com';
		saved = [
			{ origin: AWAY, share: '\\\\nas\\admin$' },
			{ origin: AWAY, share: `\\\\${host}\\media` }
		];
		const refused = ['\\\\nas\\admin$\\holiday.mp4', `\\\\${host}\\media\\a.mp4`];
		for (const [at, named] of refused.entries()) {
			shareAnswers.reached.add(named);
			notePress(sender.sender as object);
			fetchAnswers.push(
				reply({ path: null, shared_path: named, filename: 'holiday.mp4', size_bytes: 4 })
			);
			expect(await ipcRenderer.invoke(START_DRAG, `A${at}`)).toBe('dragged');
			await settle();
		}

		expect(shareAnswers.touched).toEqual([]);
		expect(addon.calls.some((one) => one.verb === 'startDrag')).toBe(false);
		expect(dialogCalls).toEqual([]);
	});

	it('uses the share once somebody said yes, and keeps the answer for that server only', async () => {
		shareAnswers.reached.add(FILE);
		dialogAnswers.push(YES);
		await drag();
		expect(saved).toEqual([{ origin: AWAY, share: SHARE }]);

		/* Another file: the first one was fetched, and is dragged from where it landed. */
		expect(await drag('A2')).toBe('dragged');
		expect(shareAnswers.touched).toEqual([FILE]);
		expect(addon.calls.at(-1)).toMatchObject({ verb: 'startDrag', path: FILE });
		expect(dialogCalls).toHaveLength(1);

		const book = shareBook(
			() => saved,
			() => undefined
		);
		expect(book.answer('http://192.168.1.31:5171', SHARE)).toBeNull();
		expect(book.answer(AWAY, '\\\\nas\\other')).toBeNull();
	});

	it('allows no share where the shell keeps no answers', async () => {
		resetElectronStub();
		registerVerbs(reachOf);
		sender.senderFrame = { url: `${AWAY}/browse`, parent: null };
		shareAnswers.reached.add(FILE);

		expect(await drag()).toBe('dragged');
		expect(shareAnswers.touched).toEqual([]);
		expect(dialogCalls).toEqual([]);
	});
});

describe('Open in Explorer from a Sift on another computer', () => {
	it('asks before the share is touched, and shows the file on a yes', async () => {
		shareAnswers.reached.add(FILE);
		dialogAnswers.push(YES);

		expect(await show()).toBe('shown');
		expect(dialogCalls).toHaveLength(1);
		expect(revealed).toEqual([FILE]);
		expect(saved).toEqual([{ origin: AWAY, share: SHARE }]);
	});

	it('asks over the window that wants the file, and takes its answer', async () => {
		const window = new BrowserWindow({});
		shareAnswers.reached.add(FILE);
		dialogAnswers.push(YES);

		expect(await show()).toBe('shown');
		expect(dialogParents).toEqual([window]);
		expect(saved).toEqual([{ origin: AWAY, share: SHARE }]);
	});

	it('shows nothing and touches nothing on a no', async () => {
		shareAnswers.reached.add(FILE);
		dialogAnswers.push(NO);

		expect(await show()).toBe('elsewhere');
		expect(shareAnswers.touched).toEqual([]);
		expect(revealed).toEqual([]);
	});
});

describe('the kept answers', () => {
	it('go with the server when it is forgotten', () => {
		const kept = [
			{ origin: AWAY, share: SHARE },
			{ origin: 'http://192.168.1.31:5171', share: SHARE }
		];
		expect(withoutServer(kept, AWAY)).toEqual([kept[1]]);
	});

	it('are saved once, and a yes after a no replaces it', () => {
		const book = shareBook(
			() => saved,
			(next) => {
				saved = next;
			}
		);
		book.keep(AWAY, SHARE, false);
		expect(book.answer(AWAY, SHARE)).toBe(false);
		book.keep(AWAY, SHARE, true);
		book.keep(AWAY, SHARE, true);
		expect(book.answer(AWAY, SHARE)).toBe(true);
		expect(saved).toEqual([{ origin: AWAY, share: SHARE }]);
	});
});
