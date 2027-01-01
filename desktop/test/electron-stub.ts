import type { Dialog } from 'electron';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

type MessageBoxResult = Awaited<ReturnType<Dialog['showMessageBox']>>;
type OpenDialogResult = Awaited<ReturnType<Dialog['showOpenDialog']>>;

type PathName = 'appData' | 'userData' | 'home' | 'temp' | 'downloads';

interface AppStub {
	isPackaged: boolean;
	getVersion(): string;
	getPath(name: PathName): string;
	whenReady(): Promise<void>;
	quit(): void;
	exit(code: number): void;
	requestSingleInstanceLock(): boolean;
	on(event: string, listener: (...args: unknown[]) => void): AppStub;
}

export const appListeners = new Map<string, (...args: unknown[]) => void>();
export const appCalls = { quit: 0, exit: [] as number[], locked: true };

export const paths: Record<string, string> = {};

export let version = '43.4.1';

export function setVersion(next: string): void {
	version = next;
}

export const app: AppStub = {
	isPackaged: false,
	getVersion: () => version,
	getPath: (name) => paths[name] ?? join(tmpdir(), 'sift-desktop-stub', name),
	whenReady: () => Promise.resolve(),
	quit: () => {
		appCalls.quit += 1;
	},
	exit: (code) => {
		appCalls.exit.push(code);
	},
	requestSingleInstanceLock: () => appCalls.locked,
	on: (event, listener) => {
		appListeners.set(event, listener);
		return app;
	}
};

export const dialogAnswers: number[] = [];
export const folderAnswers: (string[] | null)[] = [];
export const openCalls: { title?: string; buttonLabel?: string }[] = [];
export const dialogCalls: MessageBoxOptions[] = [];
export const dialogParents: unknown[] = [];

interface MessageBoxOptions {
	buttons?: string[];
	defaultId?: number;
	cancelId?: number;
	message?: string;
	detail?: string;
	title?: string;
}

export const dialog = {
	showMessageBox: async (...given: unknown[]): Promise<MessageBoxResult> => {
		dialogParents.push(given.length > 1 ? given[0] : null);
		dialogCalls.push(given[given.length - 1] as MessageBoxOptions);
		return { response: dialogAnswers.shift() ?? 0, checkboxChecked: false };
	},
	showOpenDialog: async (...given: unknown[]): Promise<OpenDialogResult> => {
		openCalls.push(given[given.length - 1] as { title?: string; buttonLabel?: string });
		const picked = folderAnswers.shift() ?? null;
		return picked === null
			? { canceled: true, filePaths: [] }
			: { canceled: false, filePaths: picked };
	},
	showMessageBoxSync: (options: MessageBoxOptions): number => {
		dialogCalls.push(options);
		return dialogAnswers.shift() ?? 0;
	},
	showErrorBox: (): void => {}
};

type Handler = (event: unknown, ...args: unknown[]) => unknown;
export const handlers = new Map<string, Handler>();

type SyncEvent = { senderFrame: unknown; sender: unknown; returnValue: unknown };
type SyncHandler = (event: SyncEvent, ...args: unknown[]) => void;
export const syncHandlers = new Map<string, SyncHandler>();

export const ipcMain = {
	handle(channel: string, listener: Handler): void {
		handlers.set(channel, listener);
	},
	on(channel: string, listener: SyncHandler): void {
		syncHandlers.set(channel, listener);
	}
};

export const listeners = new Map<string, Set<(event: unknown, ...args: unknown[]) => void>>();

export const ipcRenderer = {
	invoke(channel: string, ...args: unknown[]): Promise<unknown> {
		const found = handlers.get(channel);
		if (found === undefined) return Promise.reject(new Error(`no handler for ${channel}`));
		return Promise.resolve(found(sender, ...args));
	},
	sendSync(channel: string, ...args: unknown[]): unknown {
		const found = syncHandlers.get(channel);
		if (found === undefined) throw new Error(`no handler for ${channel}`);
		const event: SyncEvent = { ...sender, returnValue: undefined };
		found(event, ...args);
		return event.returnValue;
	},
	on(channel: string, listener: (event: unknown, ...args: unknown[]) => void): void {
		const set = listeners.get(channel) ?? new Set();
		set.add(listener);
		listeners.set(channel, set);
	},
	removeListener(channel: string, listener: (event: unknown, ...args: unknown[]) => void): void {
		listeners.get(channel)?.delete(listener);
	}
};

export const sentToPage: { channel: string; payload: unknown }[] = [];

export const sender = {
	senderFrame: { url: 'http://127.0.0.1:5171/browse', parent: null as unknown },
	sender: {
		isDestroyed: (): boolean => senderIsDestroyed.value,
		send: (channel: string, payload: unknown): void => {
			sentToPage.push({ channel, payload });
		}
	} as unknown
};

export const senderIsDestroyed = { value: false };

export const revealed: string[] = [];

export const openedPaths: string[] = [];

export const openedExternally: string[] = [];

export const shell = {
	openExternal: async (url: string): Promise<void> => {
		openedExternally.push(url);
	},
	openPath: async (target: string): Promise<string> => {
		openedPaths.push(target);
		return '';
	},
	showItemInFolder: (path: string): void => {
		revealed.push(path);
	}
};

export const clipboardContents = {
	text: '',
	image: null as string | null,
	written: null as number[] | null
};

const PNG_START = [137, 80, 78, 71];

export const nativeImage = {
	createFromBuffer: (bytes: Buffer) => ({
		bytes: [...bytes],
		isEmpty: (): boolean => !PNG_START.every((one, at) => bytes[at] === one)
	})
};

export const clipboard = {
	readText: (): string => clipboardContents.text,
	readImage: () => ({
		isEmpty: (): boolean => clipboardContents.image === null,
		toDataURL: (): string => clipboardContents.image ?? ''
	}),
	writeImage: (image: { bytes: number[] }): void => {
		clipboardContents.written = image.bytes;
	}
};

export const fetchAnswers: (Response | Error)[] = [];
export const fetched: string[] = [];

export function reply(
	body: unknown,
	{
		ok = true,
		status,
		headers = {}
	}: { ok?: boolean; status?: number; headers?: Record<string, string> } = {}
): Response {
	const text = typeof body === 'string' ? body : JSON.stringify(body);
	const bytes = new TextEncoder().encode(text);
	return {
		ok,
		status: status ?? (ok ? 200 : 500),
		headers: new Headers(headers),
		json: async () => body,
		text: async () => text,
		arrayBuffer: async () =>
			bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength),
		body:
			typeof body === 'string'
				? new ReadableStream<Uint8Array>({
						start(controller) {
							controller.enqueue(bytes);
							controller.close();
						}
					})
				: null
	} as unknown as Response;
}

export const net = {
	fetch: async (url: string): Promise<Response> => {
		fetched.push(url);
		const next = fetchAnswers.shift();
		if (next instanceof Error) throw next;
		return next ?? reply(null, { ok: false });
	}
};

// quirk: Electron silently ignores a privileged scheme that is declared after the app is ready
export const schemesDeclared: unknown[] = [];
export const protocolsHandled: string[] = [];
export const protocolHandlers = new Map<string, (request: Request) => Promise<Response>>();

export const protocol = {
	registerSchemesAsPrivileged: (schemes: unknown[]): void => {
		schemesDeclared.push(...schemes);
	},
	handle: (scheme: string, handler?: (request: Request) => Promise<Response>): void => {
		protocolsHandled.push(scheme);
		if (handler !== undefined) protocolHandlers.set(scheme, handler);
	}
};

export const trays: TrayStub[] = [];

export class TrayStub {
	tooltip = '';
	menu: MenuTemplate = [];
	destroyed = false;
	readonly listeners = new Map<string, () => void>();
	constructor(readonly icon: string) {
		trays.push(this);
	}
	setToolTip(text: string): void {
		this.tooltip = text;
	}
	setContextMenu(menu: MenuTemplate): void {
		this.menu = menu;
	}
	on(event: string, listener: () => void): this {
		this.listeners.set(event, listener);
		return this;
	}
	destroy(): void {
		this.destroyed = true;
	}
	press(label: string): void {
		const item = this.menu.find((one) => one.label === label);
		if (item?.click === undefined) throw new Error(`no menu item called ${label}`);
		item.click();
	}
}

type MenuTemplate = { label?: string; type?: string; click?: () => void }[];

export const Tray = TrayStub;

export const Menu = {
	buildFromTemplate: (template: MenuTemplate): MenuTemplate => template
};

export const contextBridge = {
	exposed: {} as Record<string, unknown>,
	exposeInMainWorld(key: string, value: unknown): void {
		contextBridge.exposed[key] = value;
	}
};

export const utilityProcess = {
	fork: (): never => {
		throw new Error('a test must never fork a real utility process');
	}
};

export const cookiesRemoved: [string, string][] = [];
export const cookiesSet: { url: string; name: string; value?: string }[] = [];

export const sessionListeners = new Map<string, (...args: never[]) => void>();

export const session = {
	defaultSession: {
		cookies: {
			get: async () => [],
			remove: async (origin: string, name: string) => {
				cookiesRemoved.push([origin, name]);
			},
			set: async (details: { url: string; name: string; value?: string }) => {
				cookiesSet.push(details);
			}
		},
		on: (event: string, listener: (...args: never[]) => void): void => {
			sessionListeners.set(event, listener);
		},
		fetch: async (url: string): Promise<Response> => {
			fetched.push(url);
			const next = fetchAnswers.shift();
			if (next instanceof Error) throw next;
			return next ?? reply(null, { ok: false });
		}
	}
};

export class WebContentsView {
	static instances: WebContentsView[] = [];
	background: string | null = null;
	bounds: { x: number; y: number; width: number; height: number } | null = null;
	closed = false;
	loaded: string[] = [];
	private readonly once = new Map<string, () => void>();
	webContents = {
		loadURL: (url: string): Promise<void> => {
			this.loaded.push(url);
			queueMicrotask(() => this.once.get('did-finish-load')?.());
			return Promise.resolve();
		},
		once: (event: string, listener: () => void): void => {
			this.once.set(event, listener);
		},
		close: (): void => {
			this.closed = true;
		},
		isDestroyed: (): boolean => this.closed,
		focus: (): void => {
			this.focused += 1;
		},
		send: (channel: string, payload: unknown): void => {
			this.told.push([channel, payload]);
		}
	};
	readonly told: [string, unknown][] = [];
	focused = 0;
	constructor(readonly options: unknown) {
		WebContentsView.instances.push(this);
	}
	setBackgroundColor(colour: string): void {
		this.background = colour;
	}
	setBounds(bounds: { x: number; y: number; width: number; height: number }): void {
		this.bounds = bounds;
	}
}

export class BrowserWindow {
	static instances: BrowserWindow[] = [];
	static fromWebContents(): BrowserWindow | null {
		return BrowserWindow.instances[0] ?? null;
	}
	openHandler: ((details: { url: string }) => { action: string }) | null = null;
	readonly pageListeners = new Map<string, (...args: never[]) => void>();
	readonly listeners = new Map<string, (...args: never[]) => void>();
	webContents = {
		setWindowOpenHandler: (handler: (details: { url: string }) => { action: string }): void => {
			this.openHandler = handler;
		},
		on: (event: string, listener: (...args: never[]) => void): void => {
			this.pageListeners.set(event, listener);
		},
		session: session.defaultSession
	};
	constructor(readonly options: unknown) {
		BrowserWindow.instances.push(this);
	}
	readonly views: WebContentsView[] = [];
	contentView = {
		addChildView: (view: WebContentsView): void => {
			this.views.push(view);
		},
		removeChildView: (view: WebContentsView): void => {
			this.views.splice(this.views.indexOf(view), 1);
		}
	};
	getContentBounds(): { x: number; y: number; width: number; height: number } {
		return { x: 0, y: 0, width: 1400, height: 900 };
	}
	removeListener(event: string): this {
		this.listeners.delete(event);
		return this;
	}
	loaded: string[] = [];
	static loadFailures: Error[] = [];
	shown = 0;
	hidden = 0;
	focused = 0;
	restored = 0;
	minimized = false;
	titleBarOverlays: { color?: string; symbolColor?: string; height?: number }[] = [];
	setTitleBarOverlay(options: { color?: string; symbolColor?: string; height?: number }): void {
		this.titleBarOverlays.push(options);
	}
	loadURL(url: string): Promise<void> {
		this.loaded.push(url);
		const failure = BrowserWindow.loadFailures.shift();
		return failure === undefined ? Promise.resolve() : Promise.reject(failure);
	}
	on(event: string, listener: (...args: never[]) => void): this {
		const before = this.listeners.get(event);
		this.listeners.set(
			event,
			before === undefined
				? listener
				: (...args: never[]) => {
						before(...args);
						listener(...args);
					}
		);
		return this;
	}
	show(): void {
		this.shown += 1;
	}
	hide(): void {
		this.hidden += 1;
	}
	focus(): void {
		this.focused += 1;
	}
	isMinimized(): boolean {
		return this.minimized;
	}
	restore(): void {
		this.restored += 1;
		this.minimized = false;
	}
	minimizes = 0;
	minimize(): void {
		this.minimizes += 1;
		this.minimized = true;
	}
	onTop: [boolean, string | undefined][] = [];
	setAlwaysOnTop(flag: boolean, level?: string): void {
		this.onTop.push([flag, level]);
	}
	aspect: number | null = null;
	setAspectRatio(ratio: number): void {
		this.aspect = ratio;
	}
	bounds = { x: 0, y: 0, width: 1400, height: 900 };
	getBounds(): { x: number; y: number; width: number; height: number } {
		return { ...this.bounds };
	}
	closed = false;
	close(): void {
		if (this.closed) return;
		this.closed = true;
		(this.listeners.get('close') as ((event: unknown) => void) | undefined)?.({
			preventDefault() {}
		});
		(this.listeners.get('closed') as (() => void) | undefined)?.();
	}
}

export const displays: {
	id: number;
	workArea: { x: number; y: number; width: number; height: number };
}[] = [{ id: 1, workArea: { x: 0, y: 0, width: 1920, height: 1040 } }];

export const screen = {
	getPrimaryDisplay: () => displays[0],
	getDisplayMatching: (rect: { x: number; y: number; width: number; height: number }) => {
		const cx = rect.x + rect.width / 2;
		const cy = rect.y + rect.height / 2;
		return (
			displays.find(
				({ workArea: a }) => cx >= a.x && cx < a.x + a.width && cy >= a.y && cy < a.y + a.height
			) ?? displays[0]
		);
	}
};

export function resetElectronStub(): void {
	for (const key of Object.keys(paths)) delete paths[key];
	dialogAnswers.length = 0;
	folderAnswers.length = 0;
	openCalls.length = 0;
	dialogCalls.length = 0;
	dialogParents.length = 0;
	handlers.clear();
	syncHandlers.clear();
	listeners.clear();
	revealed.length = 0;
	openedPaths.length = 0;
	fetchAnswers.length = 0;
	fetched.length = 0;
	sentToPage.length = 0;
	senderIsDestroyed.value = false;
	schemesDeclared.length = 0;
	protocolsHandled.length = 0;
	protocolHandlers.clear();
	clipboardContents.text = '';
	clipboardContents.image = null;
	clipboardContents.written = null;
	sender.senderFrame = { url: 'http://127.0.0.1:5171/browse', parent: null };
	contextBridge.exposed = {};
	trays.length = 0;
	BrowserWindow.instances = [];
	BrowserWindow.loadFailures = [];
	WebContentsView.instances = [];
	appListeners.clear();
	appCalls.quit = 0;
	appCalls.exit = [];
	appCalls.locked = true;
	openedExternally.length = 0;
	cookiesRemoved.length = 0;
	cookiesSet.length = 0;
	sessionListeners.clear();
	app.isPackaged = false;
	version = '43.4.1';
}
