/* The player's own window: one at a time, above other windows but below the system's own, showing
 * only Sift's popout page on the origin that opened it, with the main window's isolation. */

import { BrowserWindow, ipcMain, screen, type IpcMainInvokeEvent, type Rectangle } from 'electron';

import { CLOSE_POPOUT, OPEN_POPOUT } from './channels';
import { log } from './log';
import { originOf } from './originof';
import { POPOUT_PATH } from './origins';
import { appIconFile } from './paths';
import {
	MIN_HEIGHT,
	MIN_WIDTH,
	movedAsMuch,
	placeFor,
	remembered,
	type SavedPlace
} from './popout-place';
import { askingFrame, pressedHere, type ReachCheck } from './verbs';
import { keepInside, siftWebPreferences } from './window';

/** Above other programs' windows and below the system's own. Never `screen-saver`, which stands
 *  over what Windows draws above everything else. */
export const ON_TOP_LEVEL = 'floating';

const AN_ID = /^[0-9A-HJKMNP-TV-Z]{26}$/;
/** A week, in seconds: longer than any clip, so a larger number is not a position. */
const LONGEST_AT = 7 * 24 * 60 * 60;

/** What the window is handed: a file by id, the second it is at, whether it was paused, its shape. */
export interface PopoutHand {
	asset: string;
	at: number;
	paused: boolean;
	shape: number | null;
}

/** The hand as the shell uses it, or null: checked, not cast, since a page wrote it. */
export function handOf(v: unknown): PopoutHand | null {
	if (typeof v !== 'object' || v === null) return null;
	const o = v as Record<string, unknown>;
	if (typeof o.asset !== 'string' || !AN_ID.test(o.asset)) return null;
	const at = typeof o.at === 'number' && Number.isFinite(o.at) ? o.at : 0;
	const shape = o.shape;
	return {
		asset: o.asset,
		at: Math.min(Math.max(at, 0), LONGEST_AT),
		paused: o.paused === true,
		shape: typeof shape === 'number' && shape >= 0.1 && shape <= 10 ? shape : null
	};
}

/** The one page the window shows: the popout page on that origin, for that hand. */
export function popoutAddress(origin: string, hand: PopoutHand): string {
	const url = new URL(POPOUT_PATH, origin);
	url.searchParams.set('asset', hand.asset);
	if (hand.at > 0) url.searchParams.set('at', String(Math.round(hand.at * 1000) / 1000));
	if (hand.paused) url.searchParams.set('paused', '1');
	return url.toString();
}

/** Whether an address is the popout page on that origin, and nothing else. */
export function isPopoutOn(origin: string, url: string): boolean {
	try {
		const parsed = new URL(url);
		return parsed.origin === origin && parsed.pathname === POPOUT_PATH;
	} catch {
		return false;
	}
}

/** What the window needs of the shell. */
export interface PopoutHost {
	/** Each display's last place for the window, and keeping a new list of them. */
	places: () => SavedPlace[];
	keep: (places: SavedPlace[]) => void;
	/** The page's canvas colour, so nothing flashes before it paints. */
	canvas: () => string;
	/** The main window, whose display the window opens on. */
	main: () => BrowserWindow | null;
}

export class Popout {
	#window: BrowserWindow | null = null;
	#origin: string | null = null;

	constructor(private readonly host: PopoutHost) {}

	/** The window, while there is one. */
	get window(): BrowserWindow | null {
		return this.#window;
	}

	/** Open the window on a hand, or move the one open to it: there is never a second. */
	async open(origin: string, hand: PopoutHand): Promise<boolean> {
		let window = this.#window;
		/* A page from another Sift gets a window of its own rules, never this one re-aimed. */
		if (window !== null && this.#origin !== origin) {
			window.close();
			window = null;
		}
		if (window === null) window = this.#create(origin, hand.shape);
		else if (hand.shape !== null) window.setAspectRatio(hand.shape);
		try {
			await window.loadURL(popoutAddress(origin, hand));
		} catch (err) {
			log.warning('popout.not_loaded', { error: (err as Error).message });
			window.close();
			return false;
		}
		window.show();
		return true;
	}

	/** Close the window, which hands its file back to the page; false when there was none. */
	close(): boolean {
		const window = this.#window;
		if (window === null) return false;
		window.close();
		return true;
	}

	/** The main window closing, or hiding on close, closes this one. */
	follow(main: BrowserWindow): void {
		main.on('close', () => void this.close());
	}

	#create(origin: string, shape: number | null): BrowserWindow {
		const main = this.host.main();
		const display =
			main === null ? screen.getPrimaryDisplay() : screen.getDisplayMatching(main.getBounds());
		const icon = appIconFile();
		const asked = placeFor(this.host.places(), display, shape);
		const window = new BrowserWindow({
			...asked,
			minWidth: MIN_WIDTH,
			minHeight: MIN_HEIGHT,
			show: false,
			/* The operating system's own frame: the page draws its controls over the picture. */
			backgroundColor: this.host.canvas(),
			autoHideMenuBar: true,
			alwaysOnTop: true,
			title: 'Sift',
			...(icon === undefined ? {} : { icon }),
			webPreferences: siftWebPreferences()
		});
		window.setAlwaysOnTop(true, ON_TOP_LEVEL);
		if (shape !== null) window.setAspectRatio(shape);
		/* Only this page, ever: a link out is refused, and a page that tries to leave (a sign-in
		   ended, say) takes the window with it rather than showing something else on top. */
		keepInside(window.webContents, {
			staysInside: (url) => isPopoutOn(origin, url),
			left: () => {
				log.warning('popout.left');
				window.close();
			},
			opened: () => log.warning('popout.opened_refused')
		});
		let drawn: Rectangle | null = null;
		window.on('show', () => (drawn ??= window.getBounds()));
		window.on('close', () => this.#remember(window, display.id, asked, drawn));
		window.on('closed', () => {
			if (this.#window !== window) return;
			this.#window = null;
			this.#origin = null;
		});
		window.webContents.on('render-process-gone', (_event, details) => {
			log.error('popout.page_gone', { reason: details.reason, code: details.exitCode });
		});
		this.#window = window;
		this.#origin = origin;
		return window;
	}

	/* Kept per display, so each desk's screen has its own corner for it. */
	#remember(
		window: BrowserWindow,
		openedOn: number,
		asked: Rectangle,
		drawn: Rectangle | null
	): void {
		const left = window.getBounds();
		const display = screen.getDisplayMatching(left);
		const bounds =
			drawn !== null && display.id === openedOn ? movedAsMuch(asked, drawn, left) : left;
		this.host.keep(remembered(this.host.places(), display.id, bounds));
	}
}

/** Wire the pair up. Opening takes a real press: a window above every other is never a page's own idea. */
export function registerPopout(reachOf: ReachCheck, popout: Popout): void {
	ipcMain.handle(
		OPEN_POPOUT,
		async (event: IpcMainInvokeEvent, hand: unknown): Promise<boolean> => {
			const frame = askingFrame(event, reachOf, OPEN_POPOUT);
			const checked = handOf(hand);
			if (frame === null || checked === null) return false;
			const origin = originOf(frame.url);
			if (origin === null || !pressedHere(event, 'popout')) return false;
			return popout.open(origin, checked);
		}
	);

	ipcMain.handle(CLOSE_POPOUT, async (event: IpcMainInvokeEvent): Promise<boolean> => {
		if (askingFrame(event, reachOf, CLOSE_POPOUT) === null) return false;
		return popout.close();
	});
}
