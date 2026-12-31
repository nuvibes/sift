// SPDX-License-Identifier: AGPL-3.0-or-later
/* Every question the page asks the Sift app: answered from the app where it has the method, and
 * with an honest "no" in a browser or an older app. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { bridge, canvasHex } from './index';

type Injected = NonNullable<Window['sift']>;
type Asked = (on: typeof bridge) => Promise<unknown>;

afterEach(() => {
	delete window.sift;
	localStorage.clear();
	document.body.removeAttribute('style');
	vi.restoreAllMocks();
});

const ONLY_IN_THE_APP = { ok: false, refusal: 'This only works in the Sift app.' };
const NO_BROWSERS = { chosen: null, browsers: [] };
const HAND = { asset: 'f1', at: 3, paused: false, shape: null };

/* What is asked, the app's method for it, what it is handed, and the answer where there is no app. */
const PASSES: [string, Asked, keyof Injected, unknown[], unknown][] = [
	['suggestedLibrary', (on) => on.suggestedLibrary(), 'suggestedLibrary', [], null],
	['chooseMode', (on) => on.chooseMode('client'), 'chooseMode', ['client'], ONLY_IN_THE_APP],
	['chooseLibrary', (on) => on.chooseLibrary(true), 'chooseLibrary', [true], ONLY_IN_THE_APP],
	['setupBack', (on) => on.setupBack(), 'setupBack', [], ONLY_IN_THE_APP],
	['openLibrary', (on) => on.openLibrary('D:\\Sift'), 'openLibrary', ['D:\\Sift'], ONLY_IN_THE_APP],
	['addLibrary', (on) => on.addLibrary(), 'addLibrary', [], ONLY_IN_THE_APP],
	['forgetLibrary', (on) => on.forgetLibrary('D:\\Sift'), 'forgetLibrary', ['D:\\Sift'], null],
	['libraries', (on) => on.libraries(), 'libraries', [], null],
	['localHardware', (on) => on.localHardware(), 'localHardware', [], null],
	['machineName', (on) => on.machineName(), 'machineName', [], null],
	['chooseFile', (on) => on.chooseFile(), 'chooseFile', [], null],
	['sharing', (on) => on.sharing(), 'getSharing', [], null],
	['setSharing', (on) => on.setSharing(true), 'setSharing', [true], null],
	['storage', (on) => on.storage(), 'storage', [], null],
	['forgetMode', (on) => on.forgetMode(), 'forgetMode', [], false],
	['restartApp', (on) => on.restartApp(), 'restartApp', [], false],
	['keepRunningWhenClosed', (on) => on.keepRunningWhenClosed(), 'keepRunningWhenClosed', [], null],
	[
		'setKeepRunningWhenClosed',
		(on) => on.setKeepRunningWhenClosed(false),
		'keepRunning',
		[false],
		null
	],
	['startsWithWindows', (on) => on.startsWithWindows(), 'startsWithWindows', [], null],
	['setStartsWithWindows', (on) => on.setStartsWithWindows(true), 'startWithWindows', [true], null],
	['downloadFolder', (on) => on.downloadFolder(), 'downloadFolder', [], null],
	['chooseDownloadFolder', (on) => on.chooseDownloadFolder(), 'chooseDownloadFolder', [null], null],
	[
		'chooseDownloadFolder, reset',
		(on) => on.chooseDownloadFolder(true),
		'chooseDownloadFolder',
		[true],
		null
	],
	[
		'showInFolder',
		(on) => on.showInFolder('D:\\backup.zip'),
		'showInFolder',
		['D:\\backup.zip'],
		false
	],
	['browsers', (on) => on.browsers(), 'listBrowsers', [], NO_BROWSERS],
	['setBrowser', (on) => on.setBrowser('firefox'), 'setBrowser', ['firefox'], NO_BROWSERS],
	['shellLog', (on) => on.shellLog(200), 'shellLog', [200], null],
	[
		'dressTitleBar',
		(on) => on.dressTitleBar({ color: 'black', symbolColor: 'white' }),
		'setTitleBar',
		[{ color: 'black', symbolColor: 'white' }],
		false
	]
];

describe.each(PASSES)('%s', (_name, ask, method, handed, without) => {
	it('is answered without the app rather than thrown', async () => {
		await expect(ask(bridge)).resolves.toEqual(without);
		window.sift = {};
		await expect(ask(bridge)).resolves.toEqual(without);
	});

	it("hands the app what was asked, and the app's answer back", async () => {
		const answer = { from: 'the app' };
		const asked = vi.fn().mockResolvedValue(answer);
		window.sift = { [method]: asked } as Injected;

		await expect(ask(bridge)).resolves.toBe(answer);
		expect(asked.mock.calls).toEqual([handed]);
	});
});

/* What a control asks before it is drawn, and the one method it then calls. */
const OFFERED: [keyof typeof bridge, keyof Injected][] = [
	['canWriteClipboard', 'writeClipboard'],
	['canSetUp', 'chooseMode'],
	['canSaveServer', 'saveServer'],
	['canApplyUpdate', 'applyUpdate'],
	['canChooseFile', 'chooseFile'],
	['canShareOnNetwork', 'setSharing'],
	['canChooseBrowser', 'setBrowser'],
	['canMoveStorage', 'moveStorage'],
	['canForgetMode', 'forgetMode'],
	['canRestartApp', 'restartApp'],
	['canKeepRunningWhenClosed', 'keepRunning'],
	['canStartWithWindows', 'startWithWindows'],
	['canSwitchLibrary', 'openLibrary'],
	['canChooseDownloadFolder', 'chooseDownloadFolder'],
	['canShowInFolder', 'showInFolder'],
	['canDressTitleBar', 'setTitleBar'],
	['canKeepOnTop', 'openPopout']
];

it.each(OFFERED)('%s is true only where the app has %s', (can, method) => {
	const offered = bridge[can] as () => boolean;
	expect(offered()).toBe(false);
	window.sift = { isDesktop: true };
	expect(offered()).toBe(false);
	window.sift = { [method]: vi.fn() } as Injected;
	expect(offered()).toBe(true);
});

describe('moving where Sift keeps its files', () => {
	it('says a copy that cannot, cannot', async () => {
		await expect(bridge.moveStorage()).resolves.toEqual({
			ok: false,
			reason: "You can't move Sift's data from this copy of Sift."
		});
	});

	it('reports each step to whoever listens, until they stop', () => {
		const stop = vi.fn();
		const onStorageProgress = vi.fn((listen: (step: { copied: number; total: number }) => void) => {
			listen({ copied: 1, total: 4 });
			return stop;
		});
		window.sift = { onStorageProgress };
		const heard: unknown[] = [];

		bridge.onStorageProgress((step) => heard.push(step))();

		expect(heard).toEqual([{ copied: 1, total: 4 }]);
		expect(stop).toHaveBeenCalled();
		delete window.sift;
		expect(() => bridge.onStorageProgress(() => {})()).not.toThrow();
		expect(() => bridge.onSetupProgress(() => {})()).not.toThrow();
	});
});

describe('a picture onto the clipboard', () => {
	const picture = new Blob([new Uint8Array([1, 2, 3])]);

	it('goes as its bytes, and worked only where the app says so', async () => {
		const writeClipboard = vi.fn().mockResolvedValue(true);
		window.sift = { writeClipboard };
		await expect(bridge.writeClipboard(picture)).resolves.toBe(true);
		expect([...writeClipboard.mock.calls[0][0]]).toEqual([1, 2, 3]);

		writeClipboard.mockResolvedValue(undefined);
		await expect(bridge.writeClipboard(picture)).resolves.toBe(false);
	});

	it('did not work in a browser, or where the app failed', async () => {
		await expect(bridge.writeClipboard(picture)).resolves.toBe(false);
		window.sift = { writeClipboard: vi.fn().mockRejectedValue(new Error('no')) };
		await expect(bridge.writeClipboard(picture)).resolves.toBe(false);
	});
});

describe("the player's own window", () => {
	it('is open only where the app says it opened', async () => {
		await expect(bridge.openPopout(HAND)).resolves.toBe(false);
		await expect(bridge.closePopout()).resolves.toBe(false);
		const openPopout = vi.fn().mockResolvedValue(true);
		window.sift = { openPopout, closePopout: vi.fn().mockResolvedValue(true) };
		await expect(bridge.openPopout(HAND)).resolves.toBe(true);
		expect(openPopout).toHaveBeenCalledWith(HAND);
		await expect(bridge.closePopout()).resolves.toBe(true);
	});
});

describe('telling the window how far the page has drawn', () => {
	it('sends the look the next start opens in', () => {
		const windowStage = vi.fn().mockResolvedValue(true);
		window.sift = { windowStage };
		document.body.style.backgroundColor = 'rgb(16, 20, 255)';
		localStorage.setItem('sift.theme', 'midnight');

		bridge.tellDrawn('painted');

		expect(windowStage).toHaveBeenCalledWith('painted', {
			theme: 'midnight',
			canvas: canvasHex('rgb(16, 20, 255)')
		});
	});

	it('draws the default theme where storage is refused', () => {
		const windowStage = vi.fn().mockResolvedValue(true);
		window.sift = { windowStage };
		document.body.style.backgroundColor = 'rgb(0, 0, 0)';
		vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
			throw new Error('refused');
		});

		bridge.tellDrawn('usable');

		expect(windowStage).toHaveBeenCalledWith('usable', {
			theme: null,
			canvas: canvasHex('rgb(0, 0, 0)')
		});
	});

	it('is nothing at all in a browser', () => {
		expect(() => bridge.tellDrawn('painted')).not.toThrow();
	});
});
