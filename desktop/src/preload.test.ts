/* What the page can reach, asserted as a list. This file's value is that it is SHORT. */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import * as channels from './channels';
import { WINDOW_STAGE } from './opening';

/* The stub is re-imported INSIDE the reset, not at the top of the file. */
let exposed: Record<string, unknown>;
let stub: typeof import('../test/electron-stub');

/* Every channel, which is what the main process answers for this machine's own Sift. */
const EVERY_CHANNEL = Object.values(channels).filter((one) => one !== channels.BRIDGE_VERBS);

/** Load the preload into a page the main process answers `permitted` for. Returns what it asked. */
async function load(permitted: unknown, href?: string): Promise<unknown[][]> {
	vi.resetModules();
	stub = await import('../test/electron-stub');
	stub.resetElectronStub();
	const asked: unknown[][] = [];
	stub.ipcMain.on(channels.BRIDGE_VERBS, (event, ...args) => {
		asked.push(args);
		event.returnValue = permitted;
	});
	const had = (globalThis as { location?: unknown }).location;
	if (href !== undefined) (globalThis as { location?: unknown }).location = { href };
	try {
		// Imported for its side effect: the module IS the call.
		await import('./preload');
	} finally {
		(globalThis as { location?: unknown }).location = had;
	}
	exposed = stub.contextBridge.exposed;
	return asked;
}

beforeEach(async () => {
	await load(EVERY_CHANNEL);
});

describe('the preload', () => {
	it('exposes exactly one name, and it is `sift`', () => {
		expect(Object.keys(exposed)).toEqual(['sift']);
	});

	it('says it is the desktop application', () => {
		expect((exposed.sift as { isDesktop: boolean }).isDesktop).toBe(true);
	});

	/* The list, not the presence. Each capability arrives as it is actually built, and this is
	 * the record of what has. */
	it('carries exactly the verbs that have been built', () => {
		expect(Object.keys(exposed.sift as object)).toEqual([
			'isDesktop',
			'chooseFolder',
			/* One database file, for Migrate from Stash. Takes nothing, as the folder dialog. */
			'chooseFile',
			'startDrag',
			'onDragProgress',
			'readClipboard',
			/* A picture onto the clipboard, which a page over plain http cannot write. */
			'writeClipboard',
			/* A picture of the window or one area of it, for the player's screenshot. */
			'captureWindow',
			'saveServer',
			'lastServer',
			'connectState',
			'forgetServer',
			'chooseMode',
			'suggestedLibrary',
			'chooseLibrary',
			/* Each step of taking the library folder, pushed while it runs: the screen says what
			   the wait is instead of one sentence for all of it. */
			'onSetupProgress',
			'setupBack',
			'applyUpdate',
			'localHardware',
			'machineName',
			'getSharing',
			'setSharing',
			'shellVersion',
			'shellLog',
			'shellLogDetail',
			'saveLogArchive',
			'firewall',
			'openFirewall',
			'smbSigning',
			'setSmbSigning',
			'keepSmbSigningOff',
			'listBrowsers',
			'setBrowser',
			/* Where a saved file lands, read and chosen. */
			'downloadFolder',
			'chooseDownloadFolder',
			/* A backup Sift saved on this computer, shown in its folder. */
			'showInFolder',
			/* One file shown in its folder, named by its id. */
			'showFile',
			'storage',
			'moveStorage',
			'onStorageProgress',
			'forgetMode',
			/* Close Sift and open it again, for the settings screen's Restart. */
			'restartApp',
			/* What the close button does, and which library this copy is looking at. */
			'keepRunningWhenClosed',
			'keepRunning',
			/* Whether Sift starts when this person signs in to Windows, read and written. */
			'startsWithWindows',
			'startWithWindows',
			'libraries',
			'openLibrary',
			'addLibrary',
			'forgetLibrary',
			'setTitleBar',
			/* The player in a window of its own, kept on top, and closing it. */
			'openPopout',
			'closePopout'
		]);
		/* And each is a function, not a key left behind by a rename that a page would call and throw. */
		for (const [name, verb] of Object.entries(exposed.sift as object)) {
			if (name !== 'isDesktop') expect(typeof verb, name).toBe('function');
		}
	});

	/* A page served by another computer gets the methods the main process names for it, and the
	   screens that would offer the rest draw nothing: they feature-detect each method. */
	it('offers a page from another computer only what a client needs', async () => {
		const { verbsFor } = await import('./verbs');
		await load(verbsFor('remote'));

		expect(Object.keys(exposed.sift as object)).toEqual([
			'isDesktop',
			'startDrag',
			'onDragProgress',
			'writeClipboard',
			'captureWindow',
			'lastServer',
			'connectState',
			'applyUpdate',
			'localHardware',
			'machineName',
			'shellVersion',
			'saveLogArchive',
			'listBrowsers',
			'setBrowser',
			'downloadFolder',
			'chooseDownloadFolder',
			'showFile',
			'keepRunningWhenClosed',
			'keepRunning',
			'setTitleBar',
			'windowStage',
			'openPopout',
			'closePopout'
		]);
	});

	it('asks with the address of the document it is loading into', async () => {
		const asked = await load(EVERY_CHANNEL, 'http://192.168.1.20:5171/browse');

		expect(asked).toEqual([['http://192.168.1.20:5171/browse']]);
	});

	/* An answer it cannot read (or no answer at all) is no methods, never all of them. */
	it.each([[null], ['everything'], [[42]]])(
		'offers nothing but its name for the answer %j',
		async (answer) => {
			await load(answer);

			expect(Object.keys(exposed.sift as object)).toEqual(['isDesktop']);
		}
	);

	/* The question itself failing (no main process answering it) is no methods too. */
	it('offers nothing but its name when the question cannot be asked', async () => {
		vi.resetModules();
		stub = await import('../test/electron-stub');
		stub.resetElectronStub();
		await import('./preload');

		expect(Object.keys(stub.contextBridge.exposed.sift as object)).toEqual(['isDesktop']);
	});

	/* It takes nothing. */
	it('asks for a folder with no arguments at all', () => {
		const verbs = exposed.sift as {
			chooseFolder: (...args: unknown[]) => unknown;
		};
		expect(verbs.chooseFolder.length).toBe(0);
	});

	/* The file dialog the same: no starting path, no filter, no title from the page. */
	it('asks for a file with no arguments at all', () => {
		const verbs = exposed.sift as {
			chooseFile: (...args: unknown[]) => unknown;
		};
		expect(verbs.chooseFile.length).toBe(0);
	});
});

/* Each verb is a channel name and the payload it forwards, and nothing else crosses: no event
 * object, no extra argument, no path where an id was meant. */
describe('what each verb sends across', () => {
	type Verbs = Record<string, (...args: unknown[]) => Promise<unknown>>;

	const cases: [verb: string, channel: string, args: unknown[], forwarded?: unknown[]][] = [
		['chooseFolder', channels.CHOOSE_FOLDER, []],
		['chooseFile', channels.CHOOSE_FILE, []],
		['startDrag', channels.START_DRAG, ['01HX0000000000000000000001']],
		['readClipboard', channels.READ_CLIPBOARD, []],
		['writeClipboard', channels.WRITE_CLIPBOARD, [new Uint8Array([1])]],
		/* Only bytes cross; anything else is the empty picture, which the shell refuses. */
		['writeClipboard', channels.WRITE_CLIPBOARD, ['C:\\x'], [new Uint8Array()]],
		['captureWindow', channels.CAPTURE_WINDOW, [null]],
		['captureWindow', channels.CAPTURE_WINDOW, [{ x: 1, y: 2, width: 3, height: 4 }]],
		/* Only the four numbers cross: anything else riding on the area is left behind, and
		   something that is not an area at all is the whole window. */
		[
			'captureWindow',
			channels.CAPTURE_WINDOW,
			[{ x: 1, y: 2, width: 3, height: 4, element: 'body' }],
			[{ x: 1, y: 2, width: 3, height: 4 }]
		],
		['captureWindow', channels.CAPTURE_WINDOW, [{ x: '1', y: 2, width: 3, height: 4 }], [null]],
		['saveServer', channels.SAVE_SERVER, ['http://10.0.0.5:5171']],
		['lastServer', channels.LAST_SERVER, []],
		['connectState', channels.CONNECT_STATE, []],
		['forgetServer', channels.FORGET_SERVER, ['http://10.0.0.5:5171']],
		['chooseMode', channels.CHOOSE_MODE, ['client']],
		['suggestedLibrary', channels.SUGGESTED_LIBRARY, []],
		['chooseLibrary', channels.CHOOSE_LIBRARY, [true]],
		['setupBack', channels.SETUP_BACK, []],
		['applyUpdate', channels.APPLY_UPDATE, []],
		['localHardware', channels.LOCAL_HARDWARE, []],
		['machineName', channels.MACHINE_NAME, []],
		['getSharing', channels.GET_SHARING, []],
		['setSharing', channels.SET_SHARING, [true]],
		['shellVersion', channels.SHELL_VERSION, []],
		['shellLog', channels.SHELL_LOG, [200]],
		['shellLogDetail', channels.SHELL_LOG_DETAIL, [true, false]],
		['saveLogArchive', channels.SAVE_LOG_ARCHIVE, ['Sift log.zip']],
		['firewall', channels.GET_FIREWALL, []],
		['openFirewall', channels.OPEN_FIREWALL, ['private']],
		['smbSigning', channels.GET_SIGNING, [['\\\\nas\\photos']]],
		['setSmbSigning', channels.SET_SIGNING, [true]],
		['keepSmbSigningOff', channels.KEEP_SIGNING_OFF, []],
		['listBrowsers', channels.LIST_BROWSERS, []],
		['setBrowser', channels.SET_BROWSER, ['firefox']],
		['downloadFolder', channels.GET_DOWNLOAD_DIR, []],
		/* Only "start again" crosses as itself; anything else is the null that means "choose". */
		['chooseDownloadFolder', channels.SET_DOWNLOAD_DIR, [true]],
		['chooseDownloadFolder', channels.SET_DOWNLOAD_DIR, [null]],
		['chooseDownloadFolder', channels.SET_DOWNLOAD_DIR, ['C:\\anywhere'], [null]],
		['showInFolder', channels.SHOW_IN_FOLDER, ['C:\\Sift\\backups\\sift-backup-a.zip']],
		/* Anything that is not a path is the empty one, which the shell refuses. */
		['showInFolder', channels.SHOW_IN_FOLDER, [{ path: 'C:\\x' }], ['']],
		/* An id crosses; anything else is the empty id, which the shell refuses. */
		['showFile', channels.SHOW_FILE, ['01HX0000000000000000000007']],
		['showFile', channels.SHOW_FILE, [{ path: 'C:\\x' }], ['']],
		['openPopout', channels.OPEN_POPOUT, [{ asset: '01HX0000000000000000000007', at: 1 }]],
		['closePopout', channels.CLOSE_POPOUT, []],
		['storage', channels.GET_STORAGE, []],
		['moveStorage', channels.MOVE_STORAGE, []],
		['forgetMode', channels.FORGET_MODE, []],
		['restartApp', channels.RESTART_APP, []],
		['startsWithWindows', channels.GET_START_WITH_WINDOWS, []],
		['startWithWindows', channels.SET_START_WITH_WINDOWS, [true]],
		['keepRunningWhenClosed', channels.GET_KEEP_RUNNING, []],
		['keepRunning', channels.SET_KEEP_RUNNING, [false]],
		['libraries', channels.LIST_LIBRARIES, []],
		['openLibrary', channels.OPEN_LIBRARY, ['D:\\Other\\data']],
		['addLibrary', channels.ADD_LIBRARY, []],
		['forgetLibrary', channels.FORGET_LIBRARY, ['D:\\Other\\data']],
		['setTitleBar', channels.SET_TITLE_BAR, [{ color: '#111', symbolColor: '#eee' }]]
	];

	it.each(cases)(
		'%s asks %s with its payload and nothing else',
		async (verb, channel, args, forwarded) => {
			const crossed: unknown[][] = [];
			stub.ipcMain.handle(channel, (_event, ...got) => {
				crossed.push(got);
				return 'the answer';
			});

			await expect((exposed.sift as Verbs)[verb](...args)).resolves.toBe('the answer');

			expect(crossed).toEqual([forwarded ?? args]);
		}
	);

	/* Its channel is not in `channels.ts`, so it is offered apart from the rest. */
	it('windowStage says the stage and the look on the channel the shell hears', async () => {
		await load([WINDOW_STAGE]);
		const crossed: unknown[][] = [];
		stub.ipcMain.handle(WINDOW_STAGE, (_event, ...got) => {
			crossed.push(got);
			return true;
		});
		const look = { theme: 'dark', canvas: '#101114' };

		await expect((exposed.sift as Verbs).windowStage('painted', look)).resolves.toBe(true);

		expect(crossed).toEqual([['painted', look]]);
	});

	/* The three listeners: the payload alone reaches the page (the event object carries a `sender`
	 * that would be the whole IPC surface), and the function handed back is how it stops. */
	it.each([
		['onDragProgress', channels.DRAG_PROGRESS],
		['onStorageProgress', channels.STORAGE_PROGRESS],
		['onSetupProgress', channels.SETUP_PROGRESS]
	])('%s relays the payload alone, until told to stop', (verb, channel) => {
		const heard: unknown[] = [];
		const verbs = exposed.sift as Record<string, (listen: (p: unknown) => void) => () => void>;
		const stop = verbs[verb]((progress) => heard.push(progress));

		for (const listener of stub.listeners.get(channel) ?? []) {
			listener({ sender: 'the whole of ipc' }, { done: 3, total: 9 });
		}
		expect(heard).toEqual([{ done: 3, total: 9 }]);

		stop();
		expect(stub.listeners.get(channel)?.size ?? 0).toBe(0);
	});
});
