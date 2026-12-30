/* The player's own window: the main window's isolation, only its own page, kept on top at one
 * level, one at a time, closed with the main window, and opened only by a trusted page's press. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { BrowserWindow, ipcRenderer, resetElectronStub, sender } from '../test/electron-stub';
import { BRIDGE_VERBS, CLOSE_POPOUT, OPEN_POPOUT, SHOW_FILE } from './channels';
import { notePress, takeGesture } from './gesture';
import { log } from './log';
import type { Reach } from './origins';
import { handOf, ON_TOP_LEVEL, Popout, popoutAddress, registerPopout } from './popout';
import type { SavedPlace } from './popout-place';
import { registerVerbs } from './verbs';
import { createWindow } from './window';

const HERE = 'http://127.0.0.1:5171';
const AWAY = 'http://192.168.1.30:5171';
const FILE = '01J00000000000000000000000';
const OTHER = '01J00000000000000000000001';

const reachOf = (url: string): Reach | null =>
	url.startsWith(HERE) ? 'local' : url.startsWith(AWAY) ? 'remote' : null;

type Stub = InstanceType<typeof BrowserWindow>;

let kept: SavedPlace[];
let main: Stub | null;
let popout: Popout;

function hand(asset = FILE) {
	return { asset, at: 12.5, paused: false, shape: 16 / 9 };
}

function theWindow(): Stub {
	const window = popout.window as unknown as Stub | null;
	if (window === null) throw new Error('no popout window');
	return window;
}

/* What Chromium would do with a navigation: whether the page let it happen. */
function navigates(window: Stub, url: string): boolean {
	let refused = false;
	const listener = window.pageListeners.get('will-navigate') as unknown as (
		event: { preventDefault: () => void },
		url: string
	) => void;
	listener({ preventDefault: () => (refused = true) }, url);
	return !refused;
}

beforeEach(() => {
	resetElectronStub();
	kept = [];
	main = null;
	popout = new Popout({
		places: () => kept,
		keep: (places) => (kept = places),
		canvas: () => '#101114',
		main: () => main as unknown as Electron.BrowserWindow | null
	});
});

afterEach(() => {
	vi.restoreAllMocks();
});

describe('the window', () => {
	it('is given exactly the main window-s isolation', async () => {
		const first = createWindow({
			canvas: '#000000',
			titleBarHeight: 36,
			openOutside: () => undefined,
			staysInside: () => true,
			whatClosingDoes: () => 'quit',
			closed: () => undefined
		}) as unknown as Stub;
		await popout.open(HERE, hand());
		const prefs = (window: Stub) => (window.options as { webPreferences: unknown }).webPreferences;
		expect(prefs(theWindow())).toEqual(prefs(first));
		expect(prefs(theWindow())).toMatchObject({
			nodeIntegration: false,
			contextIsolation: true,
			sandbox: true
		});
	});

	it('stays above other windows at the floating level, never the screen saver-s', async () => {
		await popout.open(HERE, hand());
		expect(ON_TOP_LEVEL).toBe('floating');
		expect(theWindow().onTop).toEqual([[true, 'floating']]);
		expect(theWindow().aspect).toBeCloseTo(16 / 9);
	});

	it('shows the popout page on the asking origin, with the hand in its address', async () => {
		await popout.open(HERE, hand());
		expect(theWindow().loaded).toEqual([`${HERE}/popout?asset=${FILE}&at=12.5`]);
		expect(popoutAddress(AWAY, { ...hand(), at: 0, paused: true })).toBe(
			`${AWAY}/popout?asset=${FILE}&paused=1`
		);
	});

	it('may go nowhere but its own page, and closes when its page tries to leave', async () => {
		await popout.open(HERE, hand());
		const window = theWindow();
		expect(navigates(window, `${HERE}/popout?asset=${OTHER}`)).toBe(true);
		expect(window.closed).toBe(false);
		expect(navigates(window, `${AWAY}/popout?asset=${FILE}`)).toBe(false);
		expect(navigates(window, `${HERE}/login`)).toBe(false);
		expect(window.closed).toBe(true);
	});

	it('refuses an address that cannot be read, and closes', async () => {
		await popout.open(HERE, hand());
		const window = theWindow();
		expect(navigates(window, 'http://')).toBe(false);
		expect(window.closed).toBe(true);
	});

	it('is closed, never shown empty, when its page does not load, and opens the next time', async () => {
		const warned = vi.spyOn(log, 'warning');
		BrowserWindow.loadFailures.push(new Error('ERR_CONNECTION_REFUSED'));

		expect(await popout.open(HERE, hand())).toBe(false);

		const first = BrowserWindow.instances[0];
		expect(first?.shown).toBe(0);
		expect(first?.closed).toBe(true);
		expect(popout.window).toBeNull();
		expect(warned).toHaveBeenCalledWith('popout.not_loaded', { error: 'ERR_CONNECTION_REFUSED' });
		expect(await popout.open(HERE, hand())).toBe(true);
		expect(theWindow().shown).toBe(1);
	});

	it('writes its page going away to the shell log', async () => {
		const failed = vi.spyOn(log, 'error').mockImplementation(() => undefined);
		await popout.open(HERE, hand());
		const gone = theWindow().pageListeners.get('render-process-gone') as unknown as (
			event: unknown,
			details: { reason: string; exitCode: number }
		) => void;

		gone({}, { reason: 'crashed', exitCode: 5 });

		expect(failed).toHaveBeenCalledWith('popout.page_gone', { reason: 'crashed', code: 5 });
	});

	it('opens no further window', async () => {
		await popout.open(HERE, hand());
		expect(theWindow().openHandler?.({ url: `${HERE}/popout` })).toEqual({ action: 'deny' });
		expect(BrowserWindow.instances).toHaveLength(1);
	});

	it('is one at a time: a second hand moves the window that is open', async () => {
		await popout.open(HERE, hand());
		await popout.open(HERE, hand(OTHER));
		expect(BrowserWindow.instances).toHaveLength(1);
		expect(theWindow().loaded).toHaveLength(2);
		expect(theWindow().loaded[1]).toContain(OTHER);
	});

	it('is a new window for a page from another Sift, the old one closed', async () => {
		await popout.open(HERE, hand());
		const first = theWindow();
		await popout.open(AWAY, hand());
		expect(first.closed).toBe(true);
		expect(BrowserWindow.instances).toHaveLength(2);
		expect(theWindow().loaded[0]).toContain(AWAY);
	});

	it('closes with the main window, even one that only hides', async () => {
		const owner = new BrowserWindow({}) as Stub;
		popout.follow(owner as unknown as Electron.BrowserWindow);
		await popout.open(HERE, hand());
		const window = theWindow();
		owner.close();
		expect(window.closed).toBe(true);
		expect(popout.window).toBeNull();
	});

	it('remembers where it was left, on the display it was left on', async () => {
		await popout.open(HERE, hand());
		theWindow().bounds = { x: 100, y: 200, width: 640, height: 360 };
		popout.close();
		expect(kept).toEqual([{ display: 1, x: 100, y: 200, width: 640, height: 360 }]);
		await popout.open(HERE, hand());
		expect(theWindow().options).toMatchObject({ x: 100, y: 200, width: 640, height: 360 });
	});

	it('keeps its size and corner however often it is opened, where Windows rounds them', async () => {
		kept = [{ display: 1, x: 105, y: 200, width: 488, height: 274 }];
		/* What the desktop makes of a place asked for: a little larger, a little further left. */
		const drawn = { x: 100, y: 200, width: 501, height: 282 };
		for (let time = 0; time < 3; time += 1) {
			await popout.open(HERE, hand());
			theWindow().bounds = drawn;
			theWindow().listeners.get('show')?.();
			popout.close();
		}
		expect(kept).toEqual([{ display: 1, x: 105, y: 200, width: 488, height: 274 }]);

		await popout.open(HERE, hand());
		theWindow().bounds = drawn;
		theWindow().listeners.get('show')?.();
		theWindow().bounds = { ...drawn, x: 140, width: 541 };
		popout.close();
		expect(kept).toEqual([{ display: 1, x: 145, y: 200, width: 528, height: 274 }]);
	});
});

describe('the hand', () => {
	it('takes a file id, a second, a flag and a shape, and nothing else', () => {
		expect(handOf({ asset: FILE, at: 3, paused: true, shape: 1.5, url: 'https://x' })).toEqual({
			asset: FILE,
			at: 3,
			paused: true,
			shape: 1.5
		});
		expect(handOf({ asset: '../etc', at: 3 })).toBeNull();
		expect(handOf(null)).toBeNull();
		expect(handOf({ asset: FILE, at: -4, paused: 'yes', shape: 900 })).toEqual({
			asset: FILE,
			at: 0,
			paused: false,
			shape: null
		});
	});
});

describe('the verbs', () => {
	beforeEach(() => {
		registerVerbs(reachOf);
		registerPopout(reachOf, popout);
		/* A press left over from another test is used up, so "Sift saves a log only after you press Download log" means none. */
		takeGesture(sender.sender as object);
	});

	async function ask(url: string, payload: unknown = hand(), pressed = true): Promise<unknown> {
		sender.senderFrame = { url, parent: null };
		if (pressed) notePress(sender.sender as object);
		return ipcRenderer.invoke(OPEN_POPOUT, payload);
	}

	it('open the window on the asking page-s origin after a press', async () => {
		expect(await ask(`${AWAY}/browse`)).toBe(true);
		expect(theWindow().loaded[0]).toContain(`${AWAY}/popout?`);
	});

	it('refuse a page this shell does not trust', async () => {
		expect(await ask('https://example.com/browse')).toBe(false);
		expect(popout.window).toBeNull();
	});

	it('refuse a trusted page whose address has no origin', async () => {
		registerPopout(() => 'local', popout);
		expect(await ask('not an address')).toBe(false);
		expect(popout.window).toBeNull();
	});

	it('refuse without a press, and refuse a hand that names no file', async () => {
		expect(await ask(`${HERE}/browse`, hand(), false)).toBe(false);
		expect(await ask(`${HERE}/browse`, { asset: 'x' })).toBe(false);
		expect(popout.window).toBeNull();
	});

	it('offer the popout page closing and nothing else', async () => {
		sender.senderFrame = { url: `${HERE}/popout?asset=${FILE}`, parent: null };
		expect(ipcRenderer.sendSync(BRIDGE_VERBS, `${HERE}/popout?asset=${FILE}`)).toEqual([
			CLOSE_POPOUT
		]);
		expect(await ask(`${HERE}/popout?asset=${FILE}`)).toBe(false);
		notePress(sender.sender as object);
		expect(await ipcRenderer.invoke(SHOW_FILE, FILE)).toBe('unavailable');
	});

	it('close the window from either page', async () => {
		await ask(`${HERE}/browse`);
		const window = theWindow();
		sender.senderFrame = { url: `${HERE}/popout?asset=${FILE}`, parent: null };
		expect(await ipcRenderer.invoke(CLOSE_POPOUT)).toBe(true);
		expect(window.closed).toBe(true);
		expect(await ipcRenderer.invoke(CLOSE_POPOUT)).toBe(false);
	});
});
