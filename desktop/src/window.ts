import { BrowserWindow, type WebContents, type WebPreferences } from 'electron';
import * as path from 'node:path';

import { watchGestures } from './gesture';
import { log } from './log';
import { appIconFile } from './paths';
import type { Closing } from './tray';

export interface WindowHost {
	canvas: string;
	titleBarHeight: number;
	openOutside: (url: string) => void;
	staysInside: (url: string) => boolean;
	whatClosingDoes: () => Closing;
	closed: () => void;
}

export function siftWebPreferences(): WebPreferences {
	return {
		preload: path.join(__dirname, 'preload.js'),
		nodeIntegration: false,
		contextIsolation: true,
		sandbox: true,
		webSecurity: true
	};
}

export interface Inside {
	staysInside: (url: string) => boolean;
	left: (url: string) => void;
	opened: (url: string) => void;
}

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
		backgroundColor: host.canvas,
		autoHideMenuBar: true,
		titleBarStyle: 'hidden',
		titleBarOverlay: {
			color: '#1e2024',
			symbolColor: '#eef1f6',
			height: host.titleBarHeight
		},
		...(icon === undefined ? {} : { icon }),
		webPreferences: siftWebPreferences()
	});

	watchGestures(window.webContents);
	keepInside(window.webContents, {
		staysInside: host.staysInside,
		left: host.openOutside,
		opened: host.openOutside
	});

	window.on('close', (event) => {
		if (host.whatClosingDoes() !== 'hide') return;
		event.preventDefault();
		window.hide();
	});

	window.on('closed', () => {
		host.closed();
	});

	window.webContents.on('render-process-gone', (_event, details) => {
		log.error('window.page_gone', { reason: details.reason, code: details.exitCode });
	});

	return window;
}
