import { app, WebContentsView, type BrowserWindow, type WebContents } from 'electron';
import * as fs from 'node:fs';
import * as path from 'node:path';

import { doorAddress, type DoorKind } from './door';
import { log } from './log';

export const UNSAID_MS = 1_500;

export const FRAME_WAIT_MS = 400;

export const DEFAULT_CANVAS = '#0a0b10';

const uptimeMs = (): number => Math.round(process.uptime() * 1000);

export interface Look {
	theme: string | null;
	canvas: string;
}

const HEX = /^#[0-9a-fA-F]{6}$/;
const MOST_THEME = 4096;

export function lookFrom(asked: unknown): Look | null {
	const given = asked as { theme?: unknown; canvas?: unknown } | null;
	if (given === null || typeof given !== 'object') return null;
	if (typeof given.canvas !== 'string' || !HEX.test(given.canvas)) return null;
	let theme: string | null = null;
	if (typeof given.theme === 'string' && given.theme.length <= MOST_THEME) {
		try {
			const parsed: unknown = JSON.parse(given.theme);
			if (parsed !== null && typeof parsed === 'object' && !Array.isArray(parsed)) {
				theme = given.theme;
			}
		} catch {}
	}
	return { theme, canvas: given.canvas };
}

function lookFile(): string {
	return path.join(app.getPath('userData'), 'opening.json');
}

export function keptLook(): Look {
	try {
		const kept = lookFrom(JSON.parse(fs.readFileSync(lookFile(), 'utf8')));
		if (kept !== null) return kept;
	} catch {}
	return { theme: null, canvas: DEFAULT_CANVAS };
}

export function keepLook(look: Look, kept: Look = keptLook()): boolean {
	if (look.theme === kept.theme && look.canvas === kept.canvas) return false;
	try {
		const target = lookFile();
		fs.mkdirSync(path.dirname(target), { recursive: true });
		fs.writeFileSync(`${target}.tmp`, JSON.stringify(look), 'utf8');
		fs.renameSync(`${target}.tmp`, target);
		return true;
	} catch (err) {
		log.warning('window.look_unkept', { reason: err instanceof Error ? err.message : String(err) });
		return false;
	}
}

export const DOOR_PRELOAD = 'door-preload.js';

export class Opening {
	private view: WebContentsView | null;
	private unsaid: ReturnType<typeof setTimeout> | null = null;
	private taken!: () => void;
	readonly gone = new Promise<void>((done) => (this.taken = done));
	private readonly fit = (): void => {
		const bounds = this.window.getContentBounds();
		this.view?.setBounds({ x: 0, y: 0, width: bounds.width, height: bounds.height });
	};

	constructor(
		private readonly window: BrowserWindow,
		address: string,
		canvas: string,
		preload: string | null = null
	) {
		this.view = new WebContentsView({
			webPreferences: {
				...(preload === null ? {} : { preload }),
				nodeIntegration: false,
				contextIsolation: true,
				sandbox: true,
				webSecurity: true
			}
		});
		this.view.setBackgroundColor(canvas);
		window.contentView.addChildView(this.view);
		this.fit();
		window.on('resize', this.fit);
		void this.view.webContents.loadURL(address).catch(() => this.remove('failed'));
	}

	drawn(): Promise<void> {
		const view = this.view;
		if (view === null) return Promise.resolve();
		return new Promise((done) => {
			const timer = setTimeout(done, FRAME_WAIT_MS);
			view.webContents.once('did-finish-load', () => {
				clearTimeout(timer);
				done();
			});
		});
	}

	pageLoaded(): void {
		if (this.view === null || this.unsaid !== null) return;
		this.unsaid = setTimeout(() => this.remove('unsaid'), UNSAID_MS);
	}

	get showing(): boolean {
		return this.view !== null;
	}

	focus(): void {
		this.view?.webContents.focus();
	}

	get page(): WebContents | null {
		return (this.view?.webContents as WebContents | undefined) ?? null;
	}

	remove(why: 'painted' | 'unsaid' | 'failed' | 'shell page'): void {
		const view = this.view;
		if (view === null) return;
		this.view = null;
		if (this.unsaid !== null) clearTimeout(this.unsaid);
		this.window.removeListener('resize', this.fit);
		this.window.contentView.removeChildView(view);
		view.webContents.close();
		this.taken();
		log.info('window.frame_removed', { why, uptime_ms: uptimeMs() });
	}
}

export type WindowStage = 'painted' | 'usable';

export const WINDOW_STAGE = 'sift:windowStage';

export function screenOf(url: string): string {
	try {
		return `/${new URL(url).pathname.split('/')[1] ?? ''}`;
	} catch {
		return '/';
	}
}

export class StartFrame {
	readonly look: Look = keptLook();
	private opening: Opening | null = null;
	private shownInFrame = false;
	private readonly said = new Set<string>();

	constructor(private readonly startedAt: number) {}

	open(window: BrowserWindow, origin: string, kind: DoorKind, show: () => boolean): void {
		const preload = kind === 'sign-in' ? path.join(__dirname, DOOR_PRELOAD) : null;
		const address = doorAddress(origin, kind, this.look.canvas);
		const opening = new Opening(window, address, this.look.canvas, preload);
		this.opening = opening;
		void opening.drawn().then(() => {
			this.shownInFrame = show();
			if (this.shownInFrame) opening.focus();
		});
	}

	get page(): WebContents | null {
		return this.opening?.page ?? null;
	}

	get gone(): Promise<void> {
		return this.opening?.gone ?? Promise.resolve();
	}

	takeShown(): boolean {
		const shown = this.shownInFrame;
		this.shownInFrame = false;
		return shown;
	}

	get framed(): boolean {
		return this.opening !== null;
	}

	loaded(address: string, shellOrigin: string): void {
		if (address.startsWith(shellOrigin)) this.opening?.remove('shell page');
		else this.opening?.pageLoaded();
	}

	failed(): void {
		this.opening?.remove('failed');
	}

	drawn = (stage: WindowStage, asked: unknown, screen: string): void => {
		const seen = lookFrom(asked);
		if (seen !== null && keepLook(seen, this.look)) Object.assign(this.look, seen);
		this.opening?.remove('painted');
		const key = stage === 'painted' ? stage : `${stage} ${screen}`;
		if (this.said.has(key)) return;
		this.said.add(key);
		log.info(stage === 'painted' ? 'window.painted' : 'window.usable', {
			screen,
			uptime_ms: uptimeMs(),
			after_ms: Date.now() - this.startedAt
		});
	};
}
