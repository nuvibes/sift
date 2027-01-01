import { beforeEach, describe, expect, it, vi } from 'vitest';

import * as channels from './channels';
import { WINDOW_STAGE } from './opening';

let exposed: Record<string, unknown>;
let stub: typeof import('../test/electron-stub');

const EVERY_CHANNEL = Object.values(channels).filter((one) => one !== channels.BRIDGE_VERBS);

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

	it('carries exactly the verbs that have been built', () => {
		expect(Object.keys(exposed.sift as object)).toEqual([
			'isDesktop',
			'chooseFolder',
			'chooseFile',
			'startDrag',
			'onDragProgress',
			'readClipboard',
			'writeClipboard',
			'captureWindow',
			'saveServer',
			'lastServer',
			'connectState',
			'forgetServer',
			'chooseMode',
			'suggestedLibrary',
			'chooseLibrary',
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
			'downloadFolder',
			'chooseDownloadFolder',
			'showInFolder',
			'showFile',
			'storage',
			'moveStorage',
			'onStorageProgress',
			'forgetMode',
			'restartApp',
			'keepRunningWhenClosed',
			'keepRunning',
			'startsWithWindows',
			'startWithWindows',
			'libraries',
			'openLibrary',
			'addLibrary',
			'forgetLibrary',
			'setTitleBar',
			'openPopout',
			'closePopout'
		]);
		for (const [name, verb] of Object.entries(exposed.sift as object)) {
			if (name !== 'isDesktop') expect(typeof verb, name).toBe('function');
		}
	});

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

	it.each([[null], ['everything'], [[42]]])(
		'offers nothing but its name for the answer %j',
		async (answer) => {
			await load(answer);

			expect(Object.keys(exposed.sift as object)).toEqual(['isDesktop']);
		}
	);

	it('offers nothing but its name when the question cannot be asked', async () => {
		vi.resetModules();
		stub = await import('../test/electron-stub');
		stub.resetElectronStub();
		await import('./preload');

		expect(Object.keys(stub.contextBridge.exposed.sift as object)).toEqual(['isDesktop']);
	});

	it('asks for a folder with no arguments at all', () => {
		const verbs = exposed.sift as {
			chooseFolder: (...args: unknown[]) => unknown;
		};
		expect(verbs.chooseFolder.length).toBe(0);
	});

	it('asks for a file with no arguments at all', () => {
		const verbs = exposed.sift as {
			chooseFile: (...args: unknown[]) => unknown;
		};
		expect(verbs.chooseFile.length).toBe(0);
	});
});

describe('what each verb sends across', () => {
	type Verbs = Record<string, (...args: unknown[]) => Promise<unknown>>;

	const cases: [verb: string, channel: string, args: unknown[], forwarded?: unknown[]][] = [
		['chooseFolder', channels.CHOOSE_FOLDER, []],
		['chooseFile', channels.CHOOSE_FILE, []],
		['startDrag', channels.START_DRAG, ['01HX0000000000000000000001']],
		['readClipboard', channels.READ_CLIPBOARD, []],
		['writeClipboard', channels.WRITE_CLIPBOARD, [new Uint8Array([1])]],
		['writeClipboard', channels.WRITE_CLIPBOARD, ['C:\\x'], [new Uint8Array()]],
		['captureWindow', channels.CAPTURE_WINDOW, [null]],
		['captureWindow', channels.CAPTURE_WINDOW, [{ x: 1, y: 2, width: 3, height: 4 }]],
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
		['chooseDownloadFolder', channels.SET_DOWNLOAD_DIR, [true]],
		['chooseDownloadFolder', channels.SET_DOWNLOAD_DIR, [null]],
		['chooseDownloadFolder', channels.SET_DOWNLOAD_DIR, ['C:\\anywhere'], [null]],
		['showInFolder', channels.SHOW_IN_FOLDER, ['C:\\Sift\\backups\\sift-backup-a.zip']],
		['showInFolder', channels.SHOW_IN_FOLDER, [{ path: 'C:\\x' }], ['']],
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
