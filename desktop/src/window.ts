/* The window Sift is shown in: its options, what may leave it, and what closing it does. */

import { BrowserWindow, type WebContents, type WebPreferences } from 'electron';
import * as path from 'node:path';

import { watchGestures } from './gesture';
import { log } from './log';
import { appIconFile } from './paths';
import type { Closing } from './tray';

/** What the window asks of the process that owns it. */
export interface WindowHost {
	/** The page's canvas colour as the last start saw it. */
	canvas: string;
	titleBarHeight: number;
	/** Send a link out of the window. */
	openOutside: (url: string) => void;
	/** Whether an address is one the window may show. */
	staysInside: (url: string) => boolean;
	whatClosingDoes: () => Closing;
	closed: () => void;
}

/** The isolation every window showing a Sift page is given: one definition, never a second copy. */
export function siftWebPreferences(): WebPreferences {
	return {
		preload: path.join(__dirname, 'preload.js'),
		// The three that matter, none inherited silently: no Node, an isolated world, sandboxed.
		nodeIntegration: false,
		contextIsolation: true,
		sandbox: true,
		webSecurity: true
	};
}

/** What a window's page may go to, and what becomes of an address it may not. */
export interface Inside {
	staysInside: (url: string) => boolean;
	/** A navigation or a redirect refused. */
	left: (url: string) => void;
	/** A new window asked for, which is always refused. */
	opened: (url: string) => void;
}

/* Never out of Sift, by a link, a new window or a server's redirect: the window shows no address. */
export function keepInside(contents: WebContents, inside: Inside): void {
	contents.setWindowOpenHandler(({ url }) => {
		inside.opened(url);
		return { action: 'deny' };
	});
	const stayInside = (event: { preventDefault: () => void }, url: string): void => {
		if (inside.staysInside(url)) return;
		event.preventDefault();
		inside.left(url);
	};
	contents.on('will-navigate', stayInside);
	contents.on('will-redirect', (event, url, _inPage, main) => main && stayInside(event, url));
}

export function createWindow(host: WindowHost): BrowserWindow {
	const icon = appIconFile();
	const window = new BrowserWindow({
		width: 1400,
		height: 900,
		minWidth: 960,
		minHeight: 600,
		show: false,
		// The page's own canvas colour as the last start saw it, so nothing flashes before it paints.
		backgroundColor: host.canvas,
		autoHideMenuBar: true,
		/* NO OPERATING-SYSTEM TITLE BAR: a fixed-colour strip reads as somebody else's window. */
		titleBarStyle: 'hidden',
		titleBarOverlay: {
			color: '#1e2024',
			symbolColor: '#eef1f6',
			height: host.titleBarHeight
		},
		/* Spread: the project forbids passing `undefined` to an optional field. */
		...(icon === undefined ? {} : { icon }),
		webPreferences: siftWebPreferences()
	});

	watchGestures(window.webContents);
	keepInside(window.webContents, {
		staysInside: host.staysInside,
		left: host.openOutside,
		opened: host.openOutside
	});

	/* THE CLOSE BUTTON IS NOT THE QUIT BUTTON: a closed window may still be working. */
	window.on('close', (event) => {
		if (host.whatClosingDoes() !== 'hide') return;
		event.preventDefault();
		window.hide();
	});

	window.on('closed', () => {
		host.closed();
	});

	/* The page gone (a renderer crash): only the shell's log can say so. */
	window.webContents.on('render-process-gone', (_event, details) => {
		log.error('window.page_gone', { reason: details.reason, code: details.exitCode });
	});

	return window;
}
