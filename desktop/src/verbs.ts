import { app, BrowserWindow, dialog, ipcMain, shell, type IpcMainInvokeEvent } from 'electron';
import { stat } from 'node:fs/promises';
import { hostname, networkInterfaces } from 'node:os';
import { basename, win32 } from 'node:path';

import type { CaptureArea, LibraryList, Settled, SetupStep } from '../../shared/bridge';

import {
	alreadyFetched,
	arrivingAt,
	fetchToTemp,
	localFile,
	reachedHere,
	type Arriving,
	type LocalFile
} from './assets';
import { PORT } from './backend';
import { WINDOW_STAGE } from './opening';
import { describe as describeStorage, move as moveStorage, type StorageReport } from './storage';
import type { DataLocations } from './paths';
import { installed as installedBrowsers, type Browser } from './browsers';
import {
	ADD_LIBRARY,
	APPLY_UPDATE,
	CAPTURE_WINDOW,
	CHOOSE_FILE,
	CHOOSE_FOLDER,
	CHOOSE_LIBRARY,
	CHOOSE_MODE,
	SETUP_BACK,
	SETUP_PROGRESS,
	SUGGESTED_LIBRARY,
	DRAG_PROGRESS,
	FORGET_LIBRARY,
	GET_FIREWALL,
	GET_KEEP_RUNNING,
	GET_SHARING,
	GET_START_WITH_WINDOWS,
	LAST_SERVER,
	CONNECT_STATE,
	FORGET_SERVER,
	FORGET_MODE,
	RESTART_APP,
	GET_DOWNLOAD_DIR,
	GET_STORAGE,
	LIST_LIBRARIES,
	MOVE_STORAGE,
	OPEN_LIBRARY,
	STORAGE_PROGRESS,
	LIST_BROWSERS,
	LOCAL_HARDWARE,
	MACHINE_NAME,
	OPEN_FIREWALL,
	READ_CLIPBOARD,
	WRITE_CLIPBOARD,
	SAVE_SERVER,
	SET_BROWSER,
	SET_DOWNLOAD_DIR,
	SET_KEEP_RUNNING,
	SET_START_WITH_WINDOWS,
	SET_TITLE_BAR,
	SHOW_IN_FOLDER,
	SHOW_FILE,
	SET_SHARING,
	SAVE_LOG_ARCHIVE,
	SHELL_LOG,
	SHELL_LOG_DETAIL,
	SHELL_VERSION,
	START_DRAG,
	BRIDGE_VERBS
} from './channels';
import * as channels from './channels';
import { readClipboard, writeClipboardPicture, type ClipboardContents } from './clipboard';
import { firewallState, openFirewall, type FirewallReport, type FirewallScope } from './firewall';
import { GESTURE_WINDOW_MS, takeGesture } from './gesture';
import { linesAsked, log, setDetail, setHidePersonal, tail as tailShellLog } from './log';
import { originOf } from './originof';
import { isHomeNetworkAddress, onPopoutPage, type Reach } from './origins';
import { machineName, thisMachine, type LocalMachine } from './machine';
import { mayUseShare, shareOf, type ShareBook } from './shareask';
import { isHomeNetworkHost, isSharePath } from './shares';
import { registerShowFile } from './showfile';
import { registerSigning, type SigningMemory } from './signing';
import type { StartWithWindows } from './startup';
import { dragAddonFile } from './paths';
import { applyUpdate, feedAddress, type UpdateOutcome } from './update';
import { captureWindow } from './window-capture';
import type {
	Suggested,
	Setup,
	LibraryBook,
	SavedServer,
	ConnectState,
	ServerBook,
	DragOutcome,
	ShellLog,
	DownloadFolder,
	BrowserChoice
} from './verb-shapes';

export {
	ADD_LIBRARY,
	APPLY_UPDATE,
	CAPTURE_WINDOW,
	CHOOSE_FILE,
	CHOOSE_FOLDER,
	CHOOSE_LIBRARY,
	CHOOSE_MODE,
	SETUP_BACK,
	SETUP_PROGRESS,
	SUGGESTED_LIBRARY,
	DRAG_PROGRESS,
	FORGET_LIBRARY,
	GET_FIREWALL,
	GET_KEEP_RUNNING,
	GET_SHARING,
	GET_START_WITH_WINDOWS,
	LAST_SERVER,
	CONNECT_STATE,
	FORGET_SERVER,
	LIST_LIBRARIES,
	LOCAL_HARDWARE,
	MACHINE_NAME,
	OPEN_FIREWALL,
	OPEN_LIBRARY,
	READ_CLIPBOARD,
	WRITE_CLIPBOARD,
	SAVE_SERVER,
	SET_KEEP_RUNNING,
	SET_SHARING,
	SET_START_WITH_WINDOWS,
	SET_TITLE_BAR,
	SAVE_LOG_ARCHIVE,
	SHELL_LOG,
	SHELL_LOG_DETAIL,
	SHELL_VERSION,
	START_DRAG
};

export type { LibraryList };
export type {
	Suggested,
	Setup,
	LibraryBook,
	SavedServer,
	ConnectState,
	ServerBook,
	DragOutcome,
	ShellLog,
	DownloadFolder,
	BrowserChoice
};

export type ReachCheck = (url: string) => Reach | null;

export const REMOTE_VERBS: ReadonlySet<string> = new Set([
	START_DRAG,
	DRAG_PROGRESS,
	WRITE_CLIPBOARD,
	CAPTURE_WINDOW,
	LAST_SERVER,
	CONNECT_STATE,
	SHELL_VERSION,
	LOCAL_HARDWARE,
	MACHINE_NAME,
	LIST_BROWSERS,
	SET_BROWSER,
	GET_DOWNLOAD_DIR,
	SET_DOWNLOAD_DIR,
	SET_TITLE_BAR,
	GET_KEEP_RUNNING,
	SET_KEEP_RUNNING,
	SAVE_LOG_ARCHIVE,
	APPLY_UPDATE,
	WINDOW_STAGE,
	SHOW_FILE,
	channels.OPEN_POPOUT,
	channels.CLOSE_POPOUT
]);

export const POPOUT_VERBS: ReadonlySet<string> = new Set([channels.CLOSE_POPOUT]);

const EVERY_VERB: readonly string[] = (Object.values(channels) as string[])
	.filter((name) => name !== channels.BRIDGE_VERBS)
	.concat(WINDOW_STAGE);

export function verbsFor(reach: Reach | null, url = ''): string[] {
	if (reach === null) return [];
	const reached =
		reach === 'local' ? [...EVERY_VERB] : EVERY_VERB.filter((one) => REMOTE_VERBS.has(one));
	return onPopoutPage(url) ? reached.filter((one) => POPOUT_VERBS.has(one)) : reached;
}

export interface Sharing {
	enabled: boolean;
	live: boolean;
	mode: 'standalone' | 'client' | null;
	address: string | null;
	port: number;
}

interface FolderAsk {
	title: string;
	buttonLabel: string;
}

const FOR_THE_PAGE: FolderAsk = {
	title: 'Choose a folder for Sift to use',
	buttonLabel: 'Choose this folder'
};
const FOR_SAVING: FolderAsk = {
	title: 'Choose a folder to save files in',
	buttonLabel: 'Save in this folder'
};
const FOR_SIFTS_FILES: FolderAsk = {
	title: "Choose an empty folder for Sift's files",
	buttonLabel: 'Move to this folder'
};

export async function chooseFolder(
	parent: BrowserWindow | null,
	ask: FolderAsk = FOR_THE_PAGE
): Promise<string | null> {
	const options = {
		...ask,
		properties: ['openDirectory', 'dontAddToRecent'] as const
	};
	const picked =
		parent === null
			? await dialog.showOpenDialog({
					...options,
					properties: [...options.properties]
				})
			: await dialog.showOpenDialog(parent, {
					...options,
					properties: [...options.properties]
				});
	const chosen = picked.filePaths[0];
	return picked.canceled || chosen === undefined ? null : chosen;
}

export async function chooseFile(parent: BrowserWindow | null): Promise<string | null> {
	const options = {
		title: "Choose Stash's database file",
		buttonLabel: 'Choose this file',
		filters: [
			{ name: 'Databases', extensions: ['sqlite', 'sqlite3', 'db'] },
			{ name: 'All files', extensions: ['*'] }
		],
		properties: ['openFile', 'dontAddToRecent'] as const
	};
	const picked =
		parent === null
			? await dialog.showOpenDialog({
					...options,
					properties: [...options.properties]
				})
			: await dialog.showOpenDialog(parent, {
					...options,
					properties: [...options.properties]
				});
	const chosen = picked.filePaths[0];
	return picked.canceled || chosen === undefined ? null : chosen;
}

function addon(): {
	startDrag(path: string): void;
	startStreamedDrag(partial: string, finished: string, name: string, total: number): void;
} {
	// eslint-disable-next-line @typescript-eslint/no-require-imports
	return require(dragAddonFile());
}

function dragFile(filePath: string, how: 'local' | 'cached' | 'share'): void {
	log.info('drag.started', { how, path: filePath });
	addon().startDrag(filePath);
}

function dragArriving(at: Arriving, name: string, total: number | null): void {
	log.info('drag.started', {
		how: 'streamed',
		path: at.finished,
		total_bytes: total
	});
	addon().startStreamedDrag(at.partial, at.finished, name, total ?? -1);
}

function pressed(event: IpcMainInvokeEvent, reachOf: ReachCheck, what: string): boolean {
	const ok = reachOf(event.senderFrame?.url ?? '') !== 'remote' || takeGesture(event.sender);
	if (!ok) log.warning(`${what}.refused`, { why: 'no-recent-press' });
	return ok;
}

const capturedAt = new WeakMap<object, number>();

function tookACapture(contents: object, now: number = performance.now()): boolean {
	const at = capturedAt.get(contents);
	capturedAt.delete(contents);
	return at !== undefined && now >= at && now - at <= GESTURE_WINDOW_MS;
}

export function pressedHere(event: IpcMainInvokeEvent, what: string): boolean {
	const ok = takeGesture(event.sender);
	if (!ok) log.warning(`${what}.refused`, { why: 'no-recent-press' });
	return ok;
}

export function askingFrame(event: IpcMainInvokeEvent, reachOf: ReachCheck, channel: string) {
	const frame = event.senderFrame;
	if (frame === null || frame.parent !== null) return null;
	const reach = reachOf(frame.url);
	if (reach === null || (reach === 'remote' && !REMOTE_VERBS.has(channel))) return null;
	if (onPopoutPage(frame.url) && !POPOUT_VERBS.has(channel)) return null;
	return frame;
}

export interface Asking {
	url: string;
	origin: string;
}

export function askingOrigin(
	event: IpcMainInvokeEvent,
	reachOf: ReachCheck,
	channel: string
): Asking | null {
	const frame = askingFrame(event, reachOf, channel);
	if (frame === null) return null;
	const origin = originOf(frame.url);
	return origin === null ? null : { url: frame.url, origin };
}

export function isShareFromElsewhere(named: string): boolean {
	const match = /^\\\\([^\\/?.:][^\\/:]*)\\([^\\/]+)\\[^/]+$/.exec(named);
	if (match === null) return false;
	const host = (match[1] as string).toLowerCase();
	const share = match[2] as string;
	if (share.endsWith('$')) return false;
	if (!isHomeNetworkHost(host)) return false;
	if (host === 'localhost' || host === hostname().toLowerCase()) return false;
	if (ownAddresses().includes(host)) return false;
	return !named.split('\\').some((part) => part === '..' || part === '.');
}

function fromElsewhere(
	answered: LocalFile | null,
	origin: string,
	shares: ShareBook | null
): { file: LocalFile | null; unasked: string | null } {
	if (answered === null) return { file: null, unasked: null };
	const named = answered.shared_path;
	const usable =
		typeof named === 'string' && answered.size_bytes !== null && isShareFromElsewhere(named);
	const share = usable ? shareOf(named) : null;
	const known = share === null || shares === null ? false : shares.answer(origin, share);
	return {
		file: { ...answered, path: null, shared_path: known === true ? (named ?? null) : null },
		unasked: known === null ? share : null
	};
}

const BACKUP_NAME = /^sift-backup-[A-Za-z0-9._+-]+\.(zip|sqlite3)$/;

export function isBackupPath(path: unknown): path is string {
	if (typeof path !== 'string' || path === '') return false;
	if (!win32.isAbsolute(path) && !path.startsWith('/')) return false;
	return BACKUP_NAME.test(basename(path)) && BACKUP_NAME.test(win32.basename(path));
}

function isHexColor(value: unknown): value is string {
	return typeof value === 'string' && /^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(value);
}

export type MoveOutcome =
	{ ok: true; locations: DataLocations; renamed: boolean } | { ok: false; reason: string | null };

let updating = false;

export async function installNewer(
	feed: string,
	beforeLaunch: (version: string) => Promise<void>,
	{ silent = false }: { silent?: boolean } = {}
): Promise<UpdateOutcome> {
	if (updating) {
		log.info('update.not_installed', { reason: 'busy' });
		return { ok: false, reason: 'busy' };
	}
	updating = true;
	try {
		return await checkAndInstall(feed, beforeLaunch, silent);
	} finally {
		updating = false;
	}
}

async function checkAndInstall(
	feed: string,
	beforeLaunch: (version: string) => Promise<void>,
	silent: boolean
): Promise<UpdateOutcome> {
	const running = app.isPackaged ? app.getVersion() : null;
	log.info('update.checking', { running: running ?? 'a checkout', silent });
	const outcome = await applyUpdate(feed, undefined, { running, beforeLaunch, silent });
	if (outcome.ok) log.info('update.installing', { version: outcome.version });
	else if (outcome.reason === 'unverified' || outcome.reason === 'failed')
		log.warning('update.not_installed', { reason: outcome.reason });
	else log.info('update.not_installed', { reason: outcome.reason });
	return outcome;
}

export interface ShellHooks {
	feedUrl?: () => string | null;
	restart?: (() => Promise<void>) | null;
	servers?: ServerBook | null;
	sharing?: {
		read: () => Sharing;
		write: (on: boolean) => Promise<void>;
	} | null;
	links?: {
		chosen: () => string | null;
		choose: (id: string | null) => void;
	} | null;
	downloads?: {
		folder: () => string;
		chosen: () => string | null;
		choose: (dir: string | null) => void;
	} | null;
	storage?: {
		read: () => Promise<StorageReport>;
		move: (target: string, report: (copied: number, total: number) => void) => Promise<MoveOutcome>;
		forget: () => void;
	} | null;
	port?: number;
	titleBarHeight?: number | null;
	setup?: Setup | null;
	stopForUpdate?: (() => Promise<void>) | null;
	closing?: {
		keepRunning: () => boolean;
		keep: (on: boolean) => void;
	} | null;
	libraries?: LibraryBook | null;
	startup?: StartWithWindows | null;
	signing?: SigningMemory | null;
	shares?: ShareBook | null;
}

export function registerVerbs(reachOf: ReachCheck, hooks: ShellHooks = {}): void {
	const {
		feedUrl = () => null,
		restart = null,
		servers = null,
		sharing = null,
		links = null,
		downloads = null,
		storage = null,
		port = PORT,
		titleBarHeight = null,
		setup = null,
		stopForUpdate = null,
		closing = null,
		libraries = null,
		startup = null,
		signing = null,
		shares = null
	} = hooks;

	registerShowFile(reachOf, shares);
	if (signing !== null) registerSigning(reachOf, { memory: signing });
	ipcMain.on(BRIDGE_VERBS, (event, href: unknown) => {
		const named = typeof href === 'string' ? reachOf(href) : null;
		const frame = event.senderFrame;
		const top = frame !== null && frame.parent === null ? frame.url : '';
		event.returnValue = verbsFor(named ?? reachOf(top), named === null ? top : (href as string));
	});

	ipcMain.handle(CHOOSE_MODE, async (event, chosen: unknown): Promise<Settled> => {
		const frame = askingFrame(event, reachOf, CHOOSE_MODE);
		if (frame === null || setup === null) return { ok: false, refusal: null };
		if (chosen !== 'standalone' && chosen !== 'client') return { ok: false, refusal: null };
		return setup.mode(chosen);
	});

	ipcMain.handle(SETUP_BACK, async (event): Promise<Settled> => {
		const frame = askingFrame(event, reachOf, SETUP_BACK);
		if (frame === null || setup === null) return { ok: false, refusal: null };
		return setup.back();
	});

	ipcMain.handle(SUGGESTED_LIBRARY, async (event): Promise<Suggested | null> => {
		const frame = askingFrame(event, reachOf, SUGGESTED_LIBRARY);
		if (frame === null || setup === null) return null;
		return setup.suggested();
	});

	ipcMain.handle(CHOOSE_LIBRARY, async (event, pick: unknown): Promise<Settled> => {
		const frame = askingFrame(event, reachOf, CHOOSE_LIBRARY);
		if (frame === null || setup === null) return { ok: false, refusal: null };
		return setup.library(pick === true, (step) => {
			if (!event.sender.isDestroyed()) event.sender.send(SETUP_PROGRESS, step);
		});
	});

	ipcMain.handle(CHOOSE_FOLDER, async (event) => {
		const frame = askingFrame(event, reachOf, CHOOSE_FOLDER);
		if (frame === null) return null;
		return chooseFolder(BrowserWindow.fromWebContents(event.sender));
	});

	ipcMain.handle(CHOOSE_FILE, async (event) => {
		const frame = askingFrame(event, reachOf, CHOOSE_FILE);
		if (frame === null) return null;
		return chooseFile(BrowserWindow.fromWebContents(event.sender));
	});

	ipcMain.handle(START_DRAG, async (event, assetId: unknown): Promise<DragOutcome> => {
		const frame = askingOrigin(event, reachOf, START_DRAG);
		if (frame === null || typeof assetId !== 'string' || assetId === '') {
			log.warning('drag.refused', {
				why: frame === null ? 'untrusted-frame' : 'no-asset-id'
			});
			return 'unavailable';
		}
		const origin = frame.origin;
		if (!pressed(event, reachOf, 'drag')) return 'unavailable';

		const answered = await localFile(origin, assetId);
		const remote = reachOf(frame.url) === 'remote';
		const { file, unasked } = remote
			? fromElsewhere(answered, origin, shares)
			: { file: answered, unasked: null };
		const askAfter = (): void => {
			if (unasked !== null && shares !== null)
				void mayUseShare(shares, event.sender, origin, unasked);
		};
		if (file === null) {
			log.warning('drag.refused', {
				why: 'server-has-no-file',
				asset_id: assetId,
				origin
			});
			return 'unavailable';
		}

		const placed = file.holds_a_place === true;
		if (file.path !== null && !placed) {
			dragFile(file.path, 'local');
			return 'dragged';
		}

		const cached = alreadyFetched(assetId, file);
		if (cached !== null) {
			dragFile(cached, 'cached');
			askAfter();
			return 'dragged';
		}

		const began = Date.now();
		const onTheShare = placed ? null : await reachedHere(file);
		const waited = Date.now() - began;
		if (onTheShare !== null) {
			dragFile(onTheShare, 'share');
			return 'dragged';
		}
		log.info('drag.share_not_used', {
			waited_ms: waited,
			timed_out: waited >= 1500,
			shared_path: file.shared_path ?? null
		});

		void fetchToTemp(origin, assetId, file, (received, total) => {
			if (!event.sender.isDestroyed()) {
				event.sender.send(DRAG_PROGRESS, { assetId, received, total });
			}
			return true;
		}).catch(() => {});

		dragArriving(arrivingAt(assetId, file), file.filename, file.size_bytes);
		askAfter();
		return 'dragged';
	});

	ipcMain.handle(LOCAL_HARDWARE, async (event): Promise<LocalMachine | null> => {
		const frame = askingFrame(event, reachOf, LOCAL_HARDWARE);
		if (frame === null) return null;
		if (sharing !== null && sharing.read().mode !== 'client') return null;
		return thisMachine();
	});

	ipcMain.handle(MACHINE_NAME, async (event): Promise<string | null> => {
		if (askingFrame(event, reachOf, MACHINE_NAME) === null) return null;
		return machineName();
	});

	ipcMain.handle(APPLY_UPDATE, async (event): Promise<UpdateOutcome> => {
		const frame = askingFrame(event, reachOf, APPLY_UPDATE);
		if (frame === null || !pressed(event, reachOf, 'update'))
			return { ok: false, reason: 'failed' };
		return installNewer(feedAddress(feedUrl()), async () => {
			await stopForUpdate?.();
		});
	});

	ipcMain.handle(SAVE_SERVER, async (event, origin: unknown): Promise<string | null> => {
		const frame = askingFrame(event, reachOf, SAVE_SERVER);
		if (frame === null || servers === null) return 'This only works in the Sift app.';
		if (typeof origin !== 'string')
			return "That isn't a valid address. Enter one like http://192.168.1.20:5171.";
		return servers.remember(origin);
	});

	ipcMain.handle(LAST_SERVER, async (event): Promise<string | null> => {
		const frame = askingFrame(event, reachOf, LAST_SERVER);
		if (frame === null || servers === null) return null;
		return servers.last();
	});

	ipcMain.handle(CONNECT_STATE, async (event): Promise<ConnectState> => {
		const frame = askingFrame(event, reachOf, CONNECT_STATE);
		if (frame === null || servers === null) return { last: null, problem: null, servers: [] };
		return {
			last: servers.last(),
			problem: servers.problem(),
			servers: servers.saved()
		};
	});

	ipcMain.handle(FORGET_SERVER, async (event, origin: unknown): Promise<SavedServer[]> => {
		const frame = askingFrame(event, reachOf, FORGET_SERVER);
		if (frame === null || servers === null) return [];
		if (typeof origin !== 'string') return servers.saved();
		return servers.forget(origin);
	});

	ipcMain.handle(READ_CLIPBOARD, async (event): Promise<ClipboardContents | null> => {
		const frame = askingFrame(event, reachOf, READ_CLIPBOARD);
		if (frame === null) return null;
		return readClipboard();
	});

	ipcMain.handle(CAPTURE_WINDOW, async (event, area: unknown): Promise<Uint8Array | null> => {
		const frame = askingFrame(event, reachOf, CAPTURE_WINDOW);
		if (frame === null || !pressed(event, reachOf, 'capture')) return null;
		const picture = await captureWindow(event.sender, area);
		if (picture !== null) capturedAt.set(event.sender, performance.now());
		return picture;
	});

	ipcMain.handle(WRITE_CLIPBOARD, async (event, picture: unknown): Promise<boolean> => {
		const frame = askingFrame(event, reachOf, WRITE_CLIPBOARD);
		if (frame === null) return false;
		if (!tookACapture(event.sender) && !pressed(event, reachOf, 'clipboard-write')) return false;
		return writeClipboardPicture(picture);
	});

	ipcMain.handle(GET_SHARING, async (event): Promise<Sharing | null> => {
		const frame = askingFrame(event, reachOf, GET_SHARING);
		if (frame === null || sharing === null) return null;
		return sharing.read();
	});

	ipcMain.handle(SET_SHARING, async (event, on: unknown): Promise<Sharing | null> => {
		const frame = askingFrame(event, reachOf, SET_SHARING);
		if (frame === null || sharing === null) return null;
		if (typeof on !== 'boolean') return sharing.read();
		if (on && !pressedHere(event, 'sharing')) return sharing.read();
		await sharing.write(on);
		return sharing.read();
	});

	ipcMain.handle(SHELL_LOG, async (event, lines: unknown): Promise<ShellLog | null> => {
		if (askingFrame(event, reachOf, SHELL_LOG) === null) return null;
		return tailShellLog(linesAsked(typeof lines === 'number' ? lines : null));
	});

	ipcMain.handle(SHELL_LOG_DETAIL, async (event, detailed: unknown, hide?: unknown) => {
		if (askingFrame(event, reachOf, SHELL_LOG_DETAIL) === null) return null;
		if (typeof detailed !== 'boolean') return null;
		setDetail(detailed);
		if (typeof hide === 'boolean') setHidePersonal(hide);
		return detailed;
	});

	ipcMain.handle(SHELL_VERSION, async (event): Promise<string | null> => {
		const frame = askingFrame(event, reachOf, SHELL_VERSION);
		if (frame === null) return null;
		if (sharing !== null && sharing.read().mode !== 'client') return null;
		return app.isPackaged ? app.getVersion() : null;
	});

	ipcMain.handle(GET_FIREWALL, async (event): Promise<FirewallReport> => {
		const frame = askingFrame(event, reachOf, GET_FIREWALL);
		if (frame === null || sharing === null)
			return { state: 'unknown', networks: null, scope: null };
		return firewallState(port);
	});

	ipcMain.handle(OPEN_FIREWALL, async (event, scope: unknown): Promise<FirewallReport> => {
		const frame = askingFrame(event, reachOf, OPEN_FIREWALL);
		if (frame === null || sharing === null)
			return { state: 'unknown', networks: null, scope: null };
		const chosen: FirewallScope = scope === 'any' ? 'any' : 'private';
		return openFirewall(port, undefined, chosen);
	});

	ipcMain.handle(LIST_BROWSERS, async (event): Promise<BrowserChoice> => {
		const frame = askingFrame(event, reachOf, LIST_BROWSERS);
		if (frame === null || links === null) return { chosen: null, browsers: [] };
		return { chosen: links.chosen(), browsers: await installedBrowsers() };
	});

	ipcMain.handle(SET_TITLE_BAR, async (event, colors: unknown): Promise<boolean> => {
		const frame = askingFrame(event, reachOf, SET_TITLE_BAR);
		if (frame === null) return false;
		const window = BrowserWindow.fromWebContents(event.sender);
		if (window === null) return false;
		const asked = colors as { color?: unknown; symbolColor?: unknown } | null;
		const color = asked?.color;
		const symbolColor = asked?.symbolColor;
		if (titleBarHeight === null) return false;
		if (!isHexColor(color) || !isHexColor(symbolColor)) return false;
		try {
			window.setTitleBarOverlay({
				color,
				symbolColor,
				height: titleBarHeight
			});
			return true;
		} catch {
			return false;
		}
	});

	ipcMain.handle(GET_DOWNLOAD_DIR, async (event): Promise<DownloadFolder | null> => {
		const frame = askingFrame(event, reachOf, GET_DOWNLOAD_DIR);
		if (frame === null || downloads === null) return null;
		return { path: downloads.folder(), chosen: downloads.chosen() !== null };
	});

	ipcMain.handle(
		SET_DOWNLOAD_DIR,
		async (event, reset: unknown): Promise<DownloadFolder | null> => {
			const frame = askingFrame(event, reachOf, SET_DOWNLOAD_DIR);
			if (frame === null || downloads === null) return null;
			if (reset === null) {
				downloads.choose(null);
			} else {
				const picked = await chooseFolder(BrowserWindow.fromWebContents(event.sender), FOR_SAVING);
				if (picked !== null) downloads.choose(picked);
			}
			return { path: downloads.folder(), chosen: downloads.chosen() !== null };
		}
	);

	ipcMain.handle(SHOW_IN_FOLDER, async (event, path: unknown): Promise<boolean> => {
		const frame = askingFrame(event, reachOf, SHOW_IN_FOLDER);
		if (frame === null || !isBackupPath(path)) return false;
		if (isSharePath(path) && !pressedHere(event, 'show_in_folder')) return false;
		try {
			if (!(await stat(path)).isFile()) return false;
		} catch {
			return false;
		}
		shell.showItemInFolder(path);
		return true;
	});

	ipcMain.handle(GET_STORAGE, async (event): Promise<StorageReport | null> => {
		const frame = askingFrame(event, reachOf, GET_STORAGE);
		if (frame === null || storage === null) return null;
		return storage.read();
	});

	ipcMain.handle(MOVE_STORAGE, async (event): Promise<MoveOutcome> => {
		const frame = askingFrame(event, reachOf, MOVE_STORAGE);
		if (frame === null || storage === null)
			return { ok: false, reason: "You can't move Sift's data from this page." };
		const window = BrowserWindow.fromWebContents(event.sender);
		const picked = await chooseFolder(window, FOR_SIFTS_FILES);
		if (picked === null) return { ok: false, reason: null };
		return storage.move(picked, (copied, total) => {
			if (!event.sender.isDestroyed()) event.sender.send(STORAGE_PROGRESS, { copied, total });
		});
	});

	ipcMain.handle(FORGET_MODE, async (event): Promise<boolean> => {
		const frame = askingFrame(event, reachOf, FORGET_MODE);
		if (frame === null || storage === null) return false;
		storage.forget();
		return true;
	});

	ipcMain.handle(RESTART_APP, async (event): Promise<boolean> => {
		const frame = askingFrame(event, reachOf, RESTART_APP);
		if (frame === null || restart === null) return false;
		setImmediate(() => void restart());
		return true;
	});

	ipcMain.handle(SET_BROWSER, async (event, id: unknown): Promise<BrowserChoice> => {
		const frame = askingFrame(event, reachOf, SET_BROWSER);
		if (frame === null || links === null) return { chosen: null, browsers: [] };
		const browsers = await installedBrowsers();
		if (id === null) links.choose(null);
		else if (typeof id === 'string' && browsers.some((one) => one.id === id)) links.choose(id);
		return { chosen: links.chosen(), browsers };
	});

	ipcMain.handle(GET_KEEP_RUNNING, async (event): Promise<boolean | null> => {
		const frame = askingFrame(event, reachOf, GET_KEEP_RUNNING);
		if (frame === null || closing === null) return null;
		return closing.keepRunning();
	});

	ipcMain.handle(SET_KEEP_RUNNING, async (event, on: unknown): Promise<boolean | null> => {
		const frame = askingFrame(event, reachOf, SET_KEEP_RUNNING);
		if (frame === null || closing === null) return null;
		if (!pressed(event, reachOf, 'keep_running')) return closing.keepRunning();
		closing.keep(on === true);
		return closing.keepRunning();
	});

	ipcMain.handle(GET_START_WITH_WINDOWS, async (event): Promise<boolean | null> => {
		const frame = askingFrame(event, reachOf, GET_START_WITH_WINDOWS);
		if (frame === null || startup === null) return null;
		return startup.read();
	});

	ipcMain.handle(SET_START_WITH_WINDOWS, async (event, on: unknown): Promise<boolean | null> => {
		const frame = askingFrame(event, reachOf, SET_START_WITH_WINDOWS);
		if (frame === null || startup === null) return null;
		return startup.write(on === true);
	});

	ipcMain.handle(LIST_LIBRARIES, async (event): Promise<LibraryList | null> => {
		const frame = askingFrame(event, reachOf, LIST_LIBRARIES);
		if (frame === null || libraries === null) return null;
		return libraries.list();
	});

	ipcMain.handle(OPEN_LIBRARY, async (event, dataDir: unknown): Promise<Settled> => {
		const frame = askingFrame(event, reachOf, OPEN_LIBRARY);
		if (frame === null || libraries === null) return { ok: false, refusal: null };
		if (typeof dataDir !== 'string' || dataDir === '') return { ok: false, refusal: null };
		return libraries.open(dataDir);
	});

	ipcMain.handle(ADD_LIBRARY, async (event): Promise<Settled> => {
		const frame = askingFrame(event, reachOf, ADD_LIBRARY);
		if (frame === null || libraries === null) return { ok: false, refusal: null };
		return libraries.add();
	});

	ipcMain.handle(FORGET_LIBRARY, async (event, dataDir: unknown): Promise<LibraryList | null> => {
		const frame = askingFrame(event, reachOf, FORGET_LIBRARY);
		if (frame === null || libraries === null) return null;
		if (typeof dataDir !== 'string' || dataDir === '') return libraries.list();
		return libraries.forget(dataDir);
	});
}

export function networkAddress(): string | null {
	return preferredAddress(ownAddresses());
}

function ownAddresses(): string[] {
	const found: string[] = [];
	for (const entries of Object.values(networkInterfaces())) {
		for (const entry of entries ?? []) {
			if (entry.family !== 'IPv4' || entry.internal) continue;
			found.push(entry.address);
		}
	}
	return found;
}

export function preferredAddress(candidates: readonly string[]): string | null {
	return candidates.find(isHomeNetworkAddress) ?? candidates[0] ?? null;
}
