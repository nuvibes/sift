/* The opening frame: shown over the window immediately, gone when the real page has painted, and the
 * look it is drawn in kept for the next start without ever holding a picture of the library. */

import * as fs from 'node:fs';
import * as os from 'node:os';
import * as path from 'node:path';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { BrowserWindow, paths, resetElectronStub, WebContentsView } from '../test/electron-stub';
import {
	DEFAULT_CANVAS,
	DOOR_PRELOAD,
	FRAME_WAIT_MS,
	keepLook,
	keptLook,
	lookFrom,
	Opening,
	StartFrame,
	UNSAID_MS
} from './opening';
import { doorAddress } from './door';

let folder: string;

beforeEach(() => {
	resetElectronStub();
	folder = fs.mkdtempSync(path.join(os.tmpdir(), 'sift-opening-'));
	paths.userData = folder;
});

afterEach(() => {
	vi.useRealTimers();
	fs.rmSync(folder, { recursive: true, force: true });
});

const STARTING = 'sift-shell://app/door?kind=starting&canvas=10141c';
const SIGN_IN = 'sift-shell://app/door?kind=sign-in&canvas=10141c';

/* The stub stands in for Electron's window; the frame touches only what the stub has. */
const window = (): BrowserWindow => new BrowserWindow({});
const asWindow = (stub: BrowserWindow): ConstructorParameters<typeof Opening>[0] =>
	stub as unknown as ConstructorParameters<typeof Opening>[0];

describe('the look', () => {
	it('takes a mirrored theme and a hex canvas, and nothing else', () => {
		expect(lookFrom({ theme: '{"base":"slate"}', canvas: '#10141c' })).toEqual({
			theme: '{"base":"slate"}',
			canvas: '#10141c'
		});
		expect(lookFrom({ theme: 'not json', canvas: '#10141c' })).toEqual({
			theme: null,
			canvas: '#10141c'
		});
		expect(lookFrom({ theme: '[1]', canvas: '#10141c' })?.theme).toBeNull();
		expect(lookFrom({ theme: `"${'x'.repeat(5000)}"`, canvas: '#10141c' })?.theme).toBeNull();
		expect(lookFrom({ theme: '{}', canvas: 'red' })).toBeNull();
		expect(lookFrom(null)).toBeNull();
	});

	it('is kept for the next start, and the default before anything was kept', () => {
		expect(keptLook()).toEqual({ theme: null, canvas: DEFAULT_CANVAS });
		expect(keepLook({ theme: '{"base":"paper"}', canvas: '#f4f1ea' })).toBe(true);
		expect(keptLook()).toEqual({ theme: '{"base":"paper"}', canvas: '#f4f1ea' });
		expect(keepLook({ theme: '{"base":"paper"}', canvas: '#f4f1ea' })).toBe(false);
	});

	it('says when the look cannot be kept, and goes on', () => {
		// A file where the folder should be: the write fails, the start is not held up by it.
		const blocker = path.join(folder, 'blocker');
		fs.writeFileSync(blocker, '');
		paths.userData = blocker;
		expect(keepLook({ theme: '{"base":"slate"}', canvas: '#10141c' })).toBe(false);
	});

	it('reaches the door as its canvas colour, the one part of it the door draws', () => {
		expect(doorAddress('sift-shell://app', 'sign-in', '#10141c')).toBe(
			'sift-shell://app/door?kind=sign-in&canvas=10141c'
		);
		/* Anything that is not a colour is the default canvas, never text in the page. */
		expect(doorAddress('sift-shell://app', 'starting', 'red;}')).toBe(
			'sift-shell://app/door?kind=starting&canvas=0a0b10'
		);
	});
});

describe('the frame', () => {
	it('lies over the whole window in the kept canvas colour, drawn from the shell', async () => {
		const shown = window();
		const opening = new Opening(asWindow(shown), STARTING, '#10141c');
		await opening.drawn();

		const view = WebContentsView.instances[0];
		expect(shown.views).toEqual([view]);
		expect(view?.background).toBe('#10141c');
		expect(view?.bounds).toEqual({ x: 0, y: 0, width: 1400, height: 900 });
		expect(view?.loaded).toEqual([STARTING]);
		/* No preload: a starting door can ask the shell for nothing. */
		expect(JSON.stringify(view?.options)).not.toContain('preload');
	});

	it('goes when the page has painted, once, and says it has gone', async () => {
		const shown = window();
		const opening = new Opening(asWindow(shown), STARTING, '#10141c');
		let gone = false;
		void opening.gone.then(() => (gone = true));

		opening.remove('painted');
		opening.remove('painted');
		await Promise.resolve();

		expect(shown.views).toEqual([]);
		expect(WebContentsView.instances[0]?.closed).toBe(true);
		expect(opening.showing).toBe(false);
		expect(opening.page).toBeNull();
		expect(gone).toBe(true);
	});

	it('a sign-in door is the door route with its own preload, a starting door has none', () => {
		const frame = new StartFrame(Date.now());
		frame.open(asWindow(window()), 'sift-shell://app', 'sign-in', () => true);
		const signIn = WebContentsView.instances[0];
		expect(signIn?.loaded).toEqual(['sift-shell://app/door?kind=sign-in&canvas=0a0b10']);
		const preload = (signIn?.options as { webPreferences: { preload?: string; sandbox: boolean } })
			.webPreferences;
		expect(path.basename(preload.preload ?? '')).toBe(DOOR_PRELOAD);
		expect(preload.sandbox).toBe(true);
		expect(frame.page).toBe(signIn?.webContents);

		new StartFrame(Date.now()).open(asWindow(window()), 'sift-shell://app', 'starting', () => true);
		expect(JSON.stringify(WebContentsView.instances[1]?.options)).not.toContain('preload');
	});

	it('lets the window be shown when the door has loaded, and not before', async () => {
		vi.useFakeTimers();
		const opening = new Opening(asWindow(window()), SIGN_IN, '#10141c', DOOR_PRELOAD);
		const view = WebContentsView.instances[0];
		/* The load held back: the stub's own answers immediately. */
		let loaded = (): void => {};
		view!.webContents.once = (event: string, run: () => void) => {
			if (event === 'did-finish-load') loaded = run;
		};
		let drawn = false;
		void opening.drawn().then(() => (drawn = true));

		await vi.advanceTimersByTimeAsync(FRAME_WAIT_MS - 1);
		expect(drawn).toBe(false);
		loaded();
		await vi.advanceTimersByTimeAsync(0);
		expect(drawn).toBe(true);
	});

	it('shows the window from a start once its door has drawn', async () => {
		const frame = new StartFrame(Date.now());
		let shown = 0;
		frame.open(asWindow(window()), 'sift-shell://app', 'sign-in', () => {
			shown += 1;
			return true;
		});
		expect(shown).toBe(0);
		await new Promise((done) => setImmediate(done));
		expect(shown).toBe(1);
		expect(frame.takeShown()).toBe(true);
		/* The keyboard goes to the door, so typing lands in its field without a click. */
		expect(WebContentsView.instances[0]?.focused).toBe(1);
	});

	it('goes anyway a moment after a page that never says it painted has loaded', () => {
		vi.useFakeTimers();
		const shown = window();
		const opening = new Opening(asWindow(shown), STARTING, '#10141c');

		opening.pageLoaded();
		vi.advanceTimersByTime(UNSAID_MS - 1);
		expect(opening.showing).toBe(true);
		vi.advanceTimersByTime(1);
		expect(opening.showing).toBe(false);
	});

	it('is taken away by the start the moment the page says it painted', () => {
		const shown = window();
		const frame = new StartFrame(Date.now());
		frame.open(asWindow(shown), 'sift-shell://app', 'sign-in', () => true);
		expect(shown.views).toHaveLength(1);

		frame.drawn('painted', null, '/login');

		expect(shown.views).toEqual([]);
		expect(WebContentsView.instances[0]?.closed).toBe(true);
	});

	it('never holds the window back waiting for its own paint', async () => {
		vi.useFakeTimers();
		const shown = window();
		const opening = new Opening(asWindow(shown), STARTING, '#10141c');
		const view = WebContentsView.instances[0];
		view!.webContents.once = () => undefined;

		const drawn = opening.drawn();
		vi.advanceTimersByTime(FRAME_WAIT_MS);
		await expect(drawn).resolves.toBeUndefined();
	});
});
