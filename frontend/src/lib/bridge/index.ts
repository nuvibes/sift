export type DragOutcome = 'dragged' | 'unavailable';

const SHOW_FILE_OUTCOMES = ['shown', 'elsewhere', 'missing', 'unavailable'] as const;
export type ShowFileOutcome = (typeof SHOW_FILE_OUTCOMES)[number];

export interface PopoutHand {
	asset: string;
	at: number;
	paused: boolean;
	shape: number | null;
}

interface SuggestedLibrary {
	path: string;
	existing: boolean;
}

import type { components } from '$lib/api/schema';
import type { SigningChange, SigningReport } from '$lib/settings-ui/smb-signing';
import type {
	CaptureArea,
	KnownLibrary,
	LibraryList,
	Settled,
	SetupStep
} from '../../../../shared/bridge';

export type { CaptureArea };
export type { Settled, SetupStep };

type UpdateTaken = components['schemas']['UpdateTaken'];
export type UpdateOutcome = Pick<UpdateTaken, 'ok'> &
	Partial<Pick<UpdateTaken, 'version' | 'reason'>>;

export interface LocalMachine {
	cpu_model: string | null;
	thread_count: number;
	installed_ram_bytes: number | null;
	gpu_cards: { name: string | null; vram_bytes: number | null }[];
}

type ShellLog = components['schemas']['AppLog'];

export interface DragProgress {
	assetId: string;
	received: number;
	total: number | null;
}

interface NativeBridge {
	canNativeDrag(): boolean;
	startDrag(assetId: string): Promise<DragOutcome>;
	onDragProgress(listen: (progress: DragProgress) => void): () => void;
	canReadClipboard(): boolean;
	readClipboard(): Promise<{ text: string; image: string | null } | null>;
	canWriteClipboard(): boolean;
	writeClipboard(picture: Blob): Promise<boolean>;
	canCaptureWindow(): boolean;
	captureWindow(area: CaptureArea | null): Promise<Blob | null>;
	canSaveServer(): boolean;
	saveServer(origin: string): Promise<string | null>;
	lastServer(): Promise<string | null>;
	connectState(): Promise<ConnectState>;
	forgetServer(origin: string): Promise<SavedServer[]>;
	canSetUp(): boolean;
	chooseMode(mode: 'standalone' | 'client'): Promise<Settled>;
	suggestedLibrary(): Promise<SuggestedLibrary | null>;
	chooseLibrary(pick: boolean): Promise<Settled>;
	onSetupProgress(listen: (step: SetupStep) => void): () => void;
	setupBack(): Promise<Settled>;
	canApplyUpdate(): boolean;
	applyUpdate(): Promise<UpdateOutcome>;
	localHardware(): Promise<LocalMachine | null>;
	machineName(): Promise<string | null>;
	isDesktop(): boolean;
	canChooseFolder(): boolean;
	chooseFolder(): Promise<string | null>;
	canChooseFile(): boolean;
	chooseFile(): Promise<string | null>;
	canShareOnNetwork(): boolean;
	sharing(): Promise<Sharing | null>;
	setSharing(on: boolean): Promise<Sharing | null>;
	shellVersion(): Promise<string | null>;
	shellLog(lines: number): Promise<ShellLog | null>;
	shellLogDetail(detailed: boolean, hidePersonal: boolean): Promise<boolean | null>;
	canReadShellLog(): boolean;
	saveLogArchive(name: string): Promise<{ file: string } | { reason: string }>;
	canSaveLogArchive(): boolean;
	firewall(): Promise<FirewallReport>;
	openFirewall(scope?: FirewallScope): Promise<FirewallReport>;
	canChooseBrowser(): boolean;
	browsers(): Promise<BrowserChoice>;
	setBrowser(id: string | null): Promise<BrowserChoice>;

	storage(): Promise<StorageReport | null>;
	moveStorage(): Promise<MoveOutcome>;
	onStorageProgress(listen: (progress: MoveProgress) => void): () => void;
	canMoveStorage(): boolean;
	canForgetMode(): boolean;
	forgetMode(): Promise<boolean>;

	canRestartApp(): boolean;

	restartApp(): Promise<boolean>;

	keepRunningWhenClosed(): Promise<boolean | null>;
	setKeepRunningWhenClosed(on: boolean): Promise<boolean | null>;
	canKeepRunningWhenClosed(): boolean;

	startsWithWindows(): Promise<boolean | null>;
	setStartsWithWindows(on: boolean): Promise<boolean | null>;
	canStartWithWindows(): boolean;

	libraries(): Promise<LibraryList | null>;
	openLibrary(dataDir: string): Promise<Settled>;
	addLibrary(): Promise<Settled>;
	forgetLibrary(dataDir: string): Promise<LibraryList | null>;
	canSwitchLibrary(): boolean;

	downloadFolder(): Promise<DownloadFolder | null>;
	chooseDownloadFolder(reset?: true): Promise<DownloadFolder | null>;
	canChooseDownloadFolder(): boolean;

	showInFolder(path: string): Promise<boolean>;
	canShowInFolder(): boolean;
	showFile(assetId: string): Promise<ShowFileOutcome>;
	canShowFile(): boolean;
	canDressTitleBar(): boolean;
	dressTitleBar(colors: { color: string; symbolColor: string }): Promise<boolean>;
	tellDrawn(stage: WindowStage): void;
	canKeepOnTop(): boolean;
	openPopout(hand: PopoutHand): Promise<boolean>;
	closePopout(): Promise<boolean>;
}

type WindowStage = 'painted' | 'usable';

interface Look {
	theme: string | null;
	canvas: string;
}

export function canvasHex(computed: string): string | null {
	const parts = /^rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(computed);
	if (parts === null) return null;
	return `#${parts
		.slice(1, 4)
		.map((one) => Number(one).toString(16).padStart(2, '0'))
		.join('')}`;
}

function look(): Look | null {
	const canvas = canvasHex(getComputedStyle(document.body).backgroundColor);
	if (canvas === null) return null;
	let theme: string | null = null;
	try {
		theme = localStorage.getItem('sift.theme');
	} catch {}
	return { theme, canvas };
}

export type { LibraryList };

export interface BrowserChoice {
	chosen: string | null;
	browsers: { id: string; name: string }[];
}

export interface DownloadFolder {
	path: string;
	chosen: boolean;
}

export interface Sharing {
	enabled: boolean;
	live: boolean;
	mode: 'standalone' | 'client' | null;
	address: string | null;
	port: number;
}

export interface SavedServer {
	label: string;
	origin: string;
}

interface ConnectState {
	last: string | null;
	problem: string | null;
	servers: SavedServer[];
}

type FirewallState = FirewallReport['state'];

export type FirewallScope = 'private' | 'any';

export type FirewallReport = components['schemas']['FirewallView'];

function asReport(answer: FirewallReport | FirewallState | null | undefined): FirewallReport {
	if (answer === null || answer === undefined)
		return { state: 'unknown', networks: null, scope: null };
	if (typeof answer === 'string') return { state: answer, networks: null, scope: null };
	return answer;
}

interface InjectedBridge {
	isDesktop?: true;
	startDrag?: (assetId: string) => Promise<string>;
	onDragProgress?: (listen: (progress: DragProgress) => void) => () => void;
	chooseFolder?: () => Promise<string | null>;
	chooseFile?: () => Promise<string | null>;
	applyUpdate?: () => Promise<UpdateOutcome>;
	localHardware?: () => Promise<LocalMachine | null>;
	machineName?: () => Promise<string | null>;
	saveServer?: (origin: string) => Promise<string | null>;
	lastServer?: () => Promise<string | null>;
	connectState?: () => Promise<ConnectState>;
	forgetServer?: (origin: string) => Promise<SavedServer[]>;
	chooseMode?: (mode: 'standalone' | 'client') => Promise<Settled>;
	suggestedLibrary?: () => Promise<SuggestedLibrary | null>;
	chooseLibrary?: (pick: boolean) => Promise<Settled>;
	onSetupProgress?: (listen: (step: SetupStep) => void) => () => void;
	setupBack?: () => Promise<Settled>;
	readClipboard?: () => Promise<{ text: string; image: string | null } | null>;
	writeClipboard?: (picture: Uint8Array) => Promise<boolean>;
	captureWindow?: (area: CaptureArea | null) => Promise<Uint8Array | null>;
	getSharing?: () => Promise<Sharing | null>;
	setSharing?: (on: boolean) => Promise<Sharing | null>;
	shellVersion?: () => Promise<string | null>;
	shellLog?: (lines: number) => Promise<ShellLog | null>;
	shellLogDetail?: (detailed: boolean, hidePersonal?: boolean) => Promise<boolean | null>;
	saveLogArchive?: (name: string) => Promise<{ file: string } | { reason: string }>;
	firewall?: () => Promise<FirewallReport | FirewallState>;
	openFirewall?: (scope?: FirewallScope) => Promise<FirewallReport | FirewallState>;
	smbSigning?: (folders: string[]) => Promise<SigningReport | null>;
	setSmbSigning?: (on: boolean) => Promise<SigningChange>;
	keepSmbSigningOff?: () => Promise<boolean>;
	listBrowsers?: () => Promise<BrowserChoice>;
	setBrowser?: (id: string | null) => Promise<BrowserChoice>;
	storage?: () => Promise<StorageReport | null>;
	moveStorage?: () => Promise<MoveOutcome>;
	onStorageProgress?: (listen: (progress: MoveProgress) => void) => () => void;
	forgetMode?: () => Promise<boolean>;
	restartApp?: () => Promise<boolean>;
	downloadFolder?: () => Promise<DownloadFolder | null>;
	chooseDownloadFolder?: (reset: null | true) => Promise<DownloadFolder | null>;
	showInFolder?: (path: string) => Promise<boolean>;
	showFile?: (assetId: string) => Promise<string>;
	setTitleBar?: (colors: { color: string; symbolColor: string }) => Promise<boolean>;
	keepRunningWhenClosed?: () => Promise<boolean | null>;
	keepRunning?: (on: boolean) => Promise<boolean | null>;
	startsWithWindows?: () => Promise<boolean | null>;
	startWithWindows?: (on: boolean) => Promise<boolean | null>;
	libraries?: () => Promise<LibraryList | null>;
	openLibrary?: (dataDir: string) => Promise<Settled>;
	addLibrary?: () => Promise<Settled>;
	forgetLibrary?: (dataDir: string) => Promise<LibraryList | null>;
	windowStage?: (stage: WindowStage, look: Look) => Promise<boolean>;
	openPopout?: (hand: PopoutHand) => Promise<boolean>;
	closePopout?: () => Promise<boolean>;
}

declare global {
	interface Window {
		sift?: InjectedBridge;
	}
}

function injected(): InjectedBridge | undefined {
	return typeof window === 'undefined' ? undefined : window.sift;
}

export interface StorageReport {
	dataDir: string;
	cacheDir: string;
	dataBytes: number;
	cacheBytes: number;
	measuredAt: number | null;
	measuring: boolean;
}

export interface MoveProgress {
	copied: number;
	total: number;
}

type MoveOutcome =
	| {
			ok: true;
			locations: { dataDir: string; cacheDir: string };
			renamed: boolean;
			left?: string[];
	  }
	| { ok: false; reason: string | null };

export const bridge: NativeBridge = {
	canNativeDrag: () => typeof injected()?.startDrag === 'function',

	async startDrag(assetId: string): Promise<DragOutcome> {
		const answered = await injected()?.startDrag?.(assetId);
		return answered === 'dragged' ? answered : 'unavailable';
	},

	onDragProgress(listen: (progress: DragProgress) => void): () => void {
		return injected()?.onDragProgress?.(listen) ?? (() => {});
	},

	canReadClipboard: () => typeof injected()?.readClipboard === 'function',

	async readClipboard() {
		return (await injected()?.readClipboard?.()) ?? null;
	},

	canWriteClipboard: () => typeof injected()?.writeClipboard === 'function',

	async writeClipboard(picture: Blob) {
		const write = injected()?.writeClipboard;
		if (write === undefined) return false;
		try {
			return (await write(new Uint8Array(await picture.arrayBuffer()))) === true;
		} catch {
			return false;
		}
	},

	canCaptureWindow: () => typeof injected()?.captureWindow === 'function',

	async captureWindow(area: CaptureArea | null) {
		const bytes = await injected()?.captureWindow?.(area);
		if (!ArrayBuffer.isView(bytes) || bytes.byteLength === 0) return null;
		return new Blob([new Uint8Array(bytes)], { type: 'image/png' });
	},

	canSaveServer: () => typeof injected()?.saveServer === 'function',

	async saveServer(origin: string) {
		const answered = injected()?.saveServer;
		if (answered === undefined) return 'This only works in the Sift app.';
		return answered(origin);
	},

	async lastServer() {
		return (await injected()?.lastServer?.()) ?? null;
	},

	async connectState() {
		const asked = injected()?.connectState;
		if (asked !== undefined) return asked();
		return { last: await bridge.lastServer(), problem: null, servers: [] };
	},

	async forgetServer(origin: string) {
		return (await injected()?.forgetServer?.(origin)) ?? [];
	},

	canSetUp: () => typeof injected()?.chooseMode === 'function',

	async chooseMode(mode: 'standalone' | 'client') {
		const answered = injected()?.chooseMode;
		if (answered === undefined) return { ok: false, refusal: 'This only works in the Sift app.' };
		return answered(mode);
	},

	async suggestedLibrary() {
		return (await injected()?.suggestedLibrary?.()) ?? null;
	},

	async chooseLibrary(pick: boolean) {
		const answered = injected()?.chooseLibrary;
		if (answered === undefined) return { ok: false, refusal: 'This only works in the Sift app.' };
		return answered(pick);
	},

	onSetupProgress(listen: (step: SetupStep) => void) {
		return injected()?.onSetupProgress?.(listen) ?? (() => {});
	},

	async setupBack() {
		const answered = injected()?.setupBack;
		if (answered === undefined) return { ok: false, refusal: 'This only works in the Sift app.' };
		return answered();
	},

	canApplyUpdate: () => typeof injected()?.applyUpdate === 'function',

	async applyUpdate() {
		return (await injected()?.applyUpdate?.()) ?? { ok: false, reason: 'failed' };
	},

	isDesktop: () => injected()?.isDesktop === true,

	async localHardware() {
		return (await injected()?.localHardware?.()) ?? null;
	},

	async machineName() {
		return (await injected()?.machineName?.()) ?? null;
	},

	canChooseFolder: () => typeof injected()?.chooseFolder === 'function',

	async chooseFolder() {
		return (await injected()?.chooseFolder?.()) ?? null;
	},

	canChooseFile: () => typeof injected()?.chooseFile === 'function',

	async chooseFile() {
		return (await injected()?.chooseFile?.()) ?? null;
	},

	canShareOnNetwork: () => typeof injected()?.setSharing === 'function',

	async sharing() {
		return (await injected()?.getSharing?.()) ?? null;
	},

	canChooseBrowser: () => typeof injected()?.setBrowser === 'function',
	canMoveStorage: () => typeof injected()?.moveStorage === 'function',
	canForgetMode: () => typeof injected()?.forgetMode === 'function',
	canRestartApp: () => typeof injected()?.restartApp === 'function',
	async storage() {
		return (await injected()?.storage?.()) ?? null;
	},
	async moveStorage() {
		return (
			(await injected()?.moveStorage?.()) ?? {
				ok: false as const,
				reason: "You can't move Sift's data from this copy of Sift."
			}
		);
	},
	onStorageProgress(listen: (progress: MoveProgress) => void) {
		return injected()?.onStorageProgress?.(listen) ?? (() => {});
	},
	async forgetMode() {
		return (await injected()?.forgetMode?.()) ?? false;
	},
	async restartApp() {
		return (await injected()?.restartApp?.()) ?? false;
	},

	canKeepRunningWhenClosed: () => typeof injected()?.keepRunning === 'function',
	async keepRunningWhenClosed() {
		return (await injected()?.keepRunningWhenClosed?.()) ?? null;
	},
	async setKeepRunningWhenClosed(on: boolean) {
		return (await injected()?.keepRunning?.(on)) ?? null;
	},

	canStartWithWindows: () => typeof injected()?.startWithWindows === 'function',
	async startsWithWindows() {
		return (await injected()?.startsWithWindows?.()) ?? null;
	},
	async setStartsWithWindows(on: boolean) {
		return (await injected()?.startWithWindows?.(on)) ?? null;
	},

	canSwitchLibrary: () => typeof injected()?.openLibrary === 'function',
	async libraries() {
		return (await injected()?.libraries?.()) ?? null;
	},
	async openLibrary(dataDir: string) {
		const answered = injected()?.openLibrary;
		if (answered === undefined) return { ok: false, refusal: 'This only works in the Sift app.' };
		return answered(dataDir);
	},
	async addLibrary() {
		const answered = injected()?.addLibrary;
		if (answered === undefined) return { ok: false, refusal: 'This only works in the Sift app.' };
		return answered();
	},
	async forgetLibrary(dataDir: string) {
		return (await injected()?.forgetLibrary?.(dataDir)) ?? null;
	},

	canChooseDownloadFolder: () => typeof injected()?.chooseDownloadFolder === 'function',
	async downloadFolder() {
		return (await injected()?.downloadFolder?.()) ?? null;
	},
	async chooseDownloadFolder(reset?: true) {
		return (await injected()?.chooseDownloadFolder?.(reset ?? null)) ?? null;
	},

	canShowInFolder: () => typeof injected()?.showInFolder === 'function',
	async showInFolder(path: string) {
		return (await injected()?.showInFolder?.(path)) ?? false;
	},

	canShowFile: () => typeof injected()?.showFile === 'function',
	async showFile(assetId: string): Promise<ShowFileOutcome> {
		const answered = await injected()?.showFile?.(assetId);
		return SHOW_FILE_OUTCOMES.find((one) => one === answered) ?? 'unavailable';
	},

	async browsers() {
		return (await injected()?.listBrowsers?.()) ?? { chosen: null, browsers: [] };
	},

	async setBrowser(id: string | null) {
		return (await injected()?.setBrowser?.(id)) ?? { chosen: null, browsers: [] };
	},

	canDressTitleBar: () => typeof injected()?.setTitleBar === 'function',

	tellDrawn(stage: WindowStage) {
		const tell = injected()?.windowStage;
		if (typeof tell !== 'function') return;
		const seen = look();
		if (seen !== null) void tell(stage, seen).catch(() => false);
	},

	canKeepOnTop: () => typeof injected()?.openPopout === 'function',
	async openPopout(hand: PopoutHand) {
		return (await injected()?.openPopout?.(hand)) === true;
	},
	async closePopout() {
		return (await injected()?.closePopout?.()) === true;
	},

	async dressTitleBar(colors: { color: string; symbolColor: string }) {
		return (await injected()?.setTitleBar?.(colors)) ?? false;
	},

	async setSharing(on: boolean) {
		return (await injected()?.setSharing?.(on)) ?? null;
	},

	async shellVersion() {
		return (await injected()?.shellVersion?.()) ?? null;
	},

	async shellLog(lines: number) {
		return (await injected()?.shellLog?.(lines)) ?? null;
	},

	async shellLogDetail(detailed: boolean, hidePersonal: boolean) {
		return (await injected()?.shellLogDetail?.(detailed, hidePersonal)) ?? null;
	},

	canReadShellLog: () => typeof injected()?.shellLog === 'function',

	async saveLogArchive(name: string) {
		return (
			(await injected()?.saveLogArchive?.(name)) ?? {
				reason: "this version of the Sift app can't save a log"
			}
		);
	},

	canSaveLogArchive: () => typeof injected()?.saveLogArchive === 'function',

	async firewall() {
		return asReport(await injected()?.firewall?.());
	},

	async openFirewall(scope: FirewallScope = 'private') {
		return asReport(await injected()?.openFirewall?.(scope));
	}
};
