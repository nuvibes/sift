import type { CaptureArea, SetupStep } from '../../shared/bridge';
import { contextBridge, ipcRenderer } from 'electron';

const BRIDGE_VERBS = 'sift:bridgeVerbs';
const CHOOSE_FOLDER = 'sift:chooseFolder';
const CHOOSE_FILE = 'sift:chooseFile';
const START_DRAG = 'sift:startDrag';
const READ_CLIPBOARD = 'sift:readClipboard';
const WRITE_CLIPBOARD = 'sift:writeClipboard';
const CAPTURE_WINDOW = 'sift:captureWindow';
const DRAG_PROGRESS = 'sift:dragProgress';
const SETUP_PROGRESS = 'sift:setupProgress';
const APPLY_UPDATE = 'sift:applyUpdate';
const LOCAL_HARDWARE = 'sift:localHardware';
const MACHINE_NAME = 'sift:machineName';
const SAVE_SERVER = 'sift:saveServer';
const LAST_SERVER = 'sift:lastServer';
const CONNECT_STATE = 'sift:connectState';
const FORGET_SERVER = 'sift:forgetServer';
const GET_SHARING = 'sift:getSharing';
const SET_SHARING = 'sift:setSharing';
const SHELL_VERSION = 'sift:shellVersion';
const SHELL_LOG = 'sift:shellLog';
const SHELL_LOG_DETAIL = 'sift:shellLogDetail';
const SAVE_LOG_ARCHIVE = 'sift:saveLogArchive';
const GET_FIREWALL = 'sift:getFirewall';
const OPEN_FIREWALL = 'sift:openFirewall';
const GET_SIGNING = 'sift:smbSigning';
const SET_SIGNING = 'sift:setSmbSigning';
const KEEP_SIGNING_OFF = 'sift:keepSmbSigningOff';
const LIST_BROWSERS = 'sift:listBrowsers';
const SET_BROWSER = 'sift:setBrowser';
const GET_STORAGE = 'sift:getStorage';
const MOVE_STORAGE = 'sift:moveStorage';
const STORAGE_PROGRESS = 'sift:storageProgress';
const FORGET_MODE = 'sift:forgetMode';
const GET_DOWNLOAD_DIR = 'sift:getDownloadDir';
const SET_DOWNLOAD_DIR = 'sift:setDownloadDir';
const SHOW_IN_FOLDER = 'sift:showInFolder';
const SET_TITLE_BAR = 'sift:setTitleBar';
const WINDOW_STAGE = 'sift:windowStage';
const GET_KEEP_RUNNING = 'sift:getKeepRunning';
const SET_KEEP_RUNNING = 'sift:setKeepRunning';
const GET_START_WITH_WINDOWS = 'sift:startsWithWindows';
const SET_START_WITH_WINDOWS = 'sift:startWithWindows';
const LIST_LIBRARIES = 'sift:libraries';
const OPEN_LIBRARY = 'sift:openLibrary';
const ADD_LIBRARY = 'sift:addLibrary';
const FORGET_LIBRARY = 'sift:forgetLibrary';
const CHOOSE_MODE = 'sift:chooseMode';
const SUGGESTED_LIBRARY = 'sift:suggestedLibrary';
const CHOOSE_LIBRARY = 'sift:chooseLibrary';
const SETUP_BACK = 'sift:setupBack';
const RESTART_APP = 'sift:restartApp';
const SHOW_FILE = 'sift:showFile';
const OPEN_POPOUT = 'sift:openPopout';
const CLOSE_POPOUT = 'sift:closePopout';

interface ShellLog {
	lines: string[];
	path: string;
	size: number;
	present: boolean;
}

interface DragProgress {
	assetId: string;
	received: number;
	total: number | null;
}

interface StorageReport {
	dataDir: string;
	cacheDir: string;
	dataBytes: number;
	cacheBytes: number;
	measuredAt: number | null;
	measuring: boolean;
}

interface MoveProgress {
	copied: number;
	total: number;
}

type MoveOutcome =
	| {
			ok: true;
			locations: { dataDir: string; cacheDir: string };
			renamed: boolean;
			left: string[];
	  }
	| { ok: false; reason: string | null };

interface Sharing {
	enabled: boolean;
	live: boolean;
	mode: 'standalone' | 'client' | null;
	address: string | null;
	port: number;
}

type SavedServer = { label: string; origin: string };
type ConnectState = {
	last: string | null;
	problem: string | null;
	servers: SavedServer[];
};

type SigningState = 'required' | 'not_required' | 'unknown';
type SigningReport = {
	state: SigningState;
	offFromSift: boolean;
	keptOff: boolean;
	shares: boolean;
};
type SigningChange = {
	outcome: 'changed' | 'refused' | 'canceled' | 'not_held' | 'password' | 'unavailable';
	state: SigningState;
};

type FirewallReport = {
	state: 'open' | 'closed' | 'unknown';
	networks: ('Private' | 'Public' | 'Domain')[] | null;
	scope: 'private' | 'any' | null;
};

interface LocalMachine {
	cpu_model: string | null;
	thread_count: number;
	installed_ram_bytes: number | null;
	gpu_cards: { name: string | null; vram_bytes: number | null }[];
}

function areaOf(area: unknown): CaptureArea | null {
	if (typeof area !== 'object' || area === null) return null;
	const { x, y, width, height } = area as Record<string, unknown>;
	if (![x, y, width, height].every((one) => typeof one === 'number')) return null;
	return {
		x: x as number,
		y: y as number,
		width: width as number,
		height: height as number
	};
}

const api = {
	isDesktop: true as const,

	chooseFolder: (): Promise<string | null> => ipcRenderer.invoke(CHOOSE_FOLDER),

	chooseFile: (): Promise<string | null> => ipcRenderer.invoke(CHOOSE_FILE),

	startDrag: (assetId: string): Promise<string> => ipcRenderer.invoke(START_DRAG, assetId),

	onDragProgress: (listen: (progress: DragProgress) => void): (() => void) => {
		const forward = (_event: unknown, progress: DragProgress) => listen(progress);
		ipcRenderer.on(DRAG_PROGRESS, forward);
		return () => {
			ipcRenderer.removeListener(DRAG_PROGRESS, forward);
		};
	},

	readClipboard: (): Promise<{ text: string; image: string | null } | null> =>
		ipcRenderer.invoke(READ_CLIPBOARD),

	writeClipboard: (picture: Uint8Array): Promise<boolean> =>
		ipcRenderer.invoke(WRITE_CLIPBOARD, picture instanceof Uint8Array ? picture : new Uint8Array()),

	captureWindow: (area: CaptureArea | null): Promise<Uint8Array | null> =>
		ipcRenderer.invoke(CAPTURE_WINDOW, areaOf(area)),

	saveServer: (origin: string): Promise<string | null> => ipcRenderer.invoke(SAVE_SERVER, origin),
	lastServer: (): Promise<string | null> => ipcRenderer.invoke(LAST_SERVER),
	connectState: (): Promise<ConnectState> => ipcRenderer.invoke(CONNECT_STATE),
	forgetServer: (origin: string): Promise<SavedServer[]> =>
		ipcRenderer.invoke(FORGET_SERVER, origin),

	chooseMode: (mode: 'standalone' | 'client'): Promise<{ ok: boolean; refusal: string | null }> =>
		ipcRenderer.invoke(CHOOSE_MODE, mode),
	suggestedLibrary: (): Promise<{ path: string; existing: boolean } | null> =>
		ipcRenderer.invoke(SUGGESTED_LIBRARY),
	chooseLibrary: (pick: boolean): Promise<{ ok: boolean; refusal: string | null }> =>
		ipcRenderer.invoke(CHOOSE_LIBRARY, pick),
	onSetupProgress: (listen: (step: SetupStep) => void): (() => void) => {
		const relay = (_event: unknown, step: SetupStep) => listen(step);
		ipcRenderer.on(SETUP_PROGRESS, relay);
		return () => ipcRenderer.removeListener(SETUP_PROGRESS, relay);
	},
	setupBack: (): Promise<{ ok: boolean; refusal: string | null }> => ipcRenderer.invoke(SETUP_BACK),

	applyUpdate: (): Promise<{
		ok: boolean;
		version?: string;
		reason?: string;
	}> => ipcRenderer.invoke(APPLY_UPDATE),

	localHardware: (): Promise<LocalMachine | null> => ipcRenderer.invoke(LOCAL_HARDWARE),

	machineName: (): Promise<string | null> => ipcRenderer.invoke(MACHINE_NAME),

	getSharing: (): Promise<Sharing | null> => ipcRenderer.invoke(GET_SHARING),
	setSharing: (on: boolean): Promise<Sharing | null> => ipcRenderer.invoke(SET_SHARING, on),

	shellVersion: (): Promise<string | null> => ipcRenderer.invoke(SHELL_VERSION),
	shellLog: (lines: number): Promise<ShellLog | null> => ipcRenderer.invoke(SHELL_LOG, lines),
	shellLogDetail: (detailed: boolean, hidePersonal?: boolean): Promise<boolean | null> =>
		ipcRenderer.invoke(SHELL_LOG_DETAIL, detailed, hidePersonal),
	saveLogArchive: (name: string): Promise<{ file: string } | { reason: string }> =>
		ipcRenderer.invoke(SAVE_LOG_ARCHIVE, name),

	firewall: (): Promise<FirewallReport> => ipcRenderer.invoke(GET_FIREWALL),
	openFirewall: (scope?: string): Promise<FirewallReport> =>
		ipcRenderer.invoke(OPEN_FIREWALL, scope),

	smbSigning: (folders: string[]): Promise<SigningReport | null> =>
		ipcRenderer.invoke(GET_SIGNING, folders),
	setSmbSigning: (on: boolean): Promise<SigningChange> => ipcRenderer.invoke(SET_SIGNING, on),
	keepSmbSigningOff: (): Promise<boolean> => ipcRenderer.invoke(KEEP_SIGNING_OFF),

	listBrowsers: (): Promise<{
		chosen: string | null;
		browsers: { id: string; name: string }[];
	}> => ipcRenderer.invoke(LIST_BROWSERS),
	setBrowser: (
		id: string | null
	): Promise<{
		chosen: string | null;
		browsers: { id: string; name: string }[];
	}> => ipcRenderer.invoke(SET_BROWSER, id),

	downloadFolder: (): Promise<{ path: string; chosen: boolean } | null> =>
		ipcRenderer.invoke(GET_DOWNLOAD_DIR),
	chooseDownloadFolder: (reset: null | true): Promise<{ path: string; chosen: boolean } | null> =>
		ipcRenderer.invoke(SET_DOWNLOAD_DIR, reset === true ? true : null),

	showInFolder: (path: string): Promise<boolean> =>
		ipcRenderer.invoke(SHOW_IN_FOLDER, typeof path === 'string' ? path : ''),

	showFile: (assetId: string): Promise<string> =>
		ipcRenderer.invoke(SHOW_FILE, typeof assetId === 'string' ? assetId : ''),

	storage: (): Promise<StorageReport | null> => ipcRenderer.invoke(GET_STORAGE),
	moveStorage: (): Promise<MoveOutcome> => ipcRenderer.invoke(MOVE_STORAGE),
	onStorageProgress: (listen: (progress: MoveProgress) => void): (() => void) => {
		const relay = (_event: unknown, progress: MoveProgress) => listen(progress);
		ipcRenderer.on(STORAGE_PROGRESS, relay);
		return () => ipcRenderer.removeListener(STORAGE_PROGRESS, relay);
	},
	forgetMode: (): Promise<boolean> => ipcRenderer.invoke(FORGET_MODE),
	restartApp: (): Promise<boolean> => ipcRenderer.invoke(RESTART_APP),

	keepRunningWhenClosed: (): Promise<boolean | null> => ipcRenderer.invoke(GET_KEEP_RUNNING),
	keepRunning: (on: boolean): Promise<boolean | null> => ipcRenderer.invoke(SET_KEEP_RUNNING, on),

	startsWithWindows: (): Promise<boolean | null> => ipcRenderer.invoke(GET_START_WITH_WINDOWS),
	startWithWindows: (on: boolean): Promise<boolean | null> =>
		ipcRenderer.invoke(SET_START_WITH_WINDOWS, on),

	libraries: (): Promise<{
		current: string | null;
		libraries: {
			dataDir: string;
			cacheDir: string;
			name: string;
			lastOpened: number;
		}[];
	} | null> => ipcRenderer.invoke(LIST_LIBRARIES),
	openLibrary: (dataDir: string): Promise<{ ok: boolean; refusal: string | null }> =>
		ipcRenderer.invoke(OPEN_LIBRARY, dataDir),
	addLibrary: (): Promise<{ ok: boolean; refusal: string | null }> =>
		ipcRenderer.invoke(ADD_LIBRARY),
	forgetLibrary: (
		dataDir: string
	): Promise<{
		current: string | null;
		libraries: {
			dataDir: string;
			cacheDir: string;
			name: string;
			lastOpened: number;
		}[];
	} | null> => ipcRenderer.invoke(FORGET_LIBRARY, dataDir),
	setTitleBar: (colors: { color: string; symbolColor: string }): Promise<boolean> =>
		ipcRenderer.invoke(SET_TITLE_BAR, colors),
	windowStage: (
		stage: 'painted' | 'usable',
		look: { theme: string | null; canvas: string }
	): Promise<boolean> => ipcRenderer.invoke(WINDOW_STAGE, stage, look),

	openPopout: (hand: unknown): Promise<boolean> => ipcRenderer.invoke(OPEN_POPOUT, hand),
	closePopout: (): Promise<boolean> => ipcRenderer.invoke(CLOSE_POPOUT)
};

const CHANNEL_OF: Record<Exclude<keyof typeof api, 'isDesktop'>, string> = {
	chooseFolder: CHOOSE_FOLDER,
	chooseFile: CHOOSE_FILE,
	startDrag: START_DRAG,
	onDragProgress: DRAG_PROGRESS,
	readClipboard: READ_CLIPBOARD,
	writeClipboard: WRITE_CLIPBOARD,
	captureWindow: CAPTURE_WINDOW,
	saveServer: SAVE_SERVER,
	lastServer: LAST_SERVER,
	connectState: CONNECT_STATE,
	forgetServer: FORGET_SERVER,
	chooseMode: CHOOSE_MODE,
	suggestedLibrary: SUGGESTED_LIBRARY,
	chooseLibrary: CHOOSE_LIBRARY,
	onSetupProgress: SETUP_PROGRESS,
	setupBack: SETUP_BACK,
	applyUpdate: APPLY_UPDATE,
	localHardware: LOCAL_HARDWARE,
	machineName: MACHINE_NAME,
	getSharing: GET_SHARING,
	setSharing: SET_SHARING,
	shellVersion: SHELL_VERSION,
	shellLog: SHELL_LOG,
	shellLogDetail: SHELL_LOG_DETAIL,
	saveLogArchive: SAVE_LOG_ARCHIVE,
	firewall: GET_FIREWALL,
	openFirewall: OPEN_FIREWALL,
	smbSigning: GET_SIGNING,
	setSmbSigning: SET_SIGNING,
	keepSmbSigningOff: KEEP_SIGNING_OFF,
	listBrowsers: LIST_BROWSERS,
	setBrowser: SET_BROWSER,
	downloadFolder: GET_DOWNLOAD_DIR,
	chooseDownloadFolder: SET_DOWNLOAD_DIR,
	showInFolder: SHOW_IN_FOLDER,
	showFile: SHOW_FILE,
	storage: GET_STORAGE,
	moveStorage: MOVE_STORAGE,
	onStorageProgress: STORAGE_PROGRESS,
	forgetMode: FORGET_MODE,
	restartApp: RESTART_APP,
	keepRunningWhenClosed: GET_KEEP_RUNNING,
	keepRunning: SET_KEEP_RUNNING,
	startsWithWindows: GET_START_WITH_WINDOWS,
	startWithWindows: SET_START_WITH_WINDOWS,
	libraries: LIST_LIBRARIES,
	openLibrary: OPEN_LIBRARY,
	addLibrary: ADD_LIBRARY,
	forgetLibrary: FORGET_LIBRARY,
	setTitleBar: SET_TITLE_BAR,
	windowStage: WINDOW_STAGE,
	openPopout: OPEN_POPOUT,
	closePopout: CLOSE_POPOUT
};

function permitted(): Set<string> {
	try {
		const href = typeof location === 'undefined' ? '' : location.href;
		const answer: unknown = ipcRenderer.sendSync(BRIDGE_VERBS, href);
		return new Set(Array.isArray(answer) ? answer.filter((one) => typeof one === 'string') : []);
	} catch {
		return new Set();
	}
}

const allowed = permitted();
const offered: Record<string, unknown> = { isDesktop: api.isDesktop };
for (const [method, channel] of Object.entries(CHANNEL_OF)) {
	if (allowed.has(channel)) offered[method] = api[method as keyof typeof CHANNEL_OF];
}

contextBridge.exposeInMainWorld('sift', offered);
