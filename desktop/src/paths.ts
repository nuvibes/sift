import { app } from 'electron';
import * as fs from 'node:fs';
import * as path from 'node:path';

export interface DataLocations {
	dataDir: string;
	cacheDir: string;
}

export function defaultDataLocations(): DataLocations {
	const base = path.join(app.getPath('appData'), '..', 'Local', 'Sift');
	return {
		dataDir: path.resolve(base, 'data'),
		cacheDir: path.resolve(base, 'cache')
	};
}

export function settingsFile(): string {
	return path.join(app.getPath('userData'), 'desktop.json');
}

export function backendLogFile(): string {
	return path.join(app.getPath('userData'), 'backend.log');
}

export function shellLogFile(): string {
	return path.join(app.getPath('userData'), 'shell.log');
}

export function bundlePaths(): { python: string; vendorBin: string } {
	if (app.isPackaged) {
		return {
			python: path.join(process.resourcesPath, 'runtime', 'python.exe'),
			vendorBin: path.join(process.resourcesPath, 'vendor', 'bin')
		};
	}
	const root = path.resolve(__dirname, '..', '..');
	return {
		python: path.join(root, '.venv', 'Scripts', 'python.exe'),
		vendorBin: path.join(root, 'vendor', 'bin')
	};
}

export function dragAddonFile(): string {
	return app.isPackaged
		? path.join(process.resourcesPath, 'native', 'drag.node')
		: path.resolve(__dirname, '..', 'native', 'drag', 'build', 'Release', 'drag.node');
}

export function appIconFile(): string | undefined {
	if (app.isPackaged) return undefined;
	return path.resolve(__dirname, '..', 'installer', 'icon.ico');
}

export function trayIconFile(): string | null {
	const file = app.isPackaged
		? path.join(process.resourcesPath, 'icon.ico')
		: path.resolve(__dirname, '..', 'installer', 'icon.ico');
	return fs.existsSync(file) ? file : null;
}

export function clientFiles(): string {
	const root = app.isPackaged ? process.resourcesPath : path.resolve(__dirname, '..', '..');
	return app.isPackaged
		? path.join(root, 'runtime', 'Lib', 'site-packages', 'sift', 'web')
		: path.join(root, 'src', 'sift', 'web');
}
