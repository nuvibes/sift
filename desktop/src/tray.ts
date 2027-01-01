import { Menu, Tray, type MenuItemConstructorOptions } from 'electron';

export type Closing = 'hide' | 'quit';

export function whatClosingDoes(keepRunning: boolean, quitting: boolean): Closing {
	if (quitting) return 'quit';
	return keepRunning ? 'hide' : 'quit';
}

export interface TrayVerbs {
	open(): void;
	quit(): void;
}

export function trayMenuTemplate(verbs: TrayVerbs): MenuItemConstructorOptions[] {
	return [
		{ label: 'Open Sift', click: () => verbs.open() },
		{ type: 'separator' },
		{ label: 'Quit Sift', click: () => verbs.quit() }
	];
}

export function showInTray(iconFile: string | null, verbs: TrayVerbs): Tray | null {
	if (iconFile === null) return null;
	const tray = new Tray(iconFile);
	tray.setToolTip('Sift');
	tray.setContextMenu(Menu.buildFromTemplate(trayMenuTemplate(verbs)));
	tray.on('double-click', () => verbs.open());
	return tray;
}
