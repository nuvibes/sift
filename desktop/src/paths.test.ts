import * as path from 'node:path';

import { beforeEach, describe, expect, it } from 'vitest';

import { app, paths as stubPaths, resetElectronStub } from '../test/electron-stub';
import {
	appIconFile,
	backendLogFile,
	bundlePaths,
	defaultDataLocations,
	dragAddonFile,
	settingsFile,
	trayIconFile
} from './paths';

beforeEach(() => {
	resetElectronStub();
});

describe('defaultDataLocations', () => {
	it('lands under Local, never Roaming', () => {
		stubPaths.appData = path.join('C:', 'Users', 'someone', 'AppData', 'Roaming');
		const { dataDir, cacheDir } = defaultDataLocations();
		const local = path.join('C:', 'Users', 'someone', 'AppData', 'Local', 'Sift');
		expect(dataDir).toBe(path.join(local, 'data'));
		expect(cacheDir).toBe(path.join(local, 'cache'));
	});

	it('keeps the two apart, because one can be rebuilt and one cannot', () => {
		stubPaths.appData = path.join('C:', 'p', 'Roaming');
		const { dataDir, cacheDir } = defaultDataLocations();
		expect(dataDir).not.toBe(cacheDir);
	});
});

describe('settingsFile', () => {
	it('sits in the profile, not in the data folder', () => {
		stubPaths.userData = path.join('C:', 'Users', 'someone', 'AppData', 'Roaming', 'Sift');
		stubPaths.appData = path.join('C:', 'Users', 'someone', 'AppData', 'Roaming');
		expect(settingsFile()).toBe(path.join(stubPaths.userData, 'desktop.json'));
		expect(settingsFile().startsWith(defaultDataLocations().dataDir)).toBe(false);
	});
});

describe('backendLogFile', () => {
	it('is somewhere a person can be told to look', () => {
		stubPaths.userData = path.join('C:', 'profile');
		expect(backendLogFile()).toBe(path.join('C:', 'profile', 'backend.log'));
	});
});

describe('bundlePaths', () => {
	it('reads from the source tree when it is not packaged', () => {
		app.isPackaged = false;
		const { python, vendorBin } = bundlePaths();
		expect(python.endsWith(path.join('.venv', 'Scripts', 'python.exe'))).toBe(true);
		expect(vendorBin.endsWith(path.join('vendor', 'bin'))).toBe(true);
	});

	it('reads from the installed resources when it is packaged', () => {
		const real = process.resourcesPath;
		Object.defineProperty(process, 'resourcesPath', {
			value: path.join('C:', 'Program Files', 'Sift', 'resources'),
			configurable: true
		});
		try {
			app.isPackaged = true;
			const { python, vendorBin } = bundlePaths();
			const resources = path.join('C:', 'Program Files', 'Sift', 'resources');
			expect(python).toBe(path.join(resources, 'runtime', 'python.exe'));
			expect(python).not.toContain('.venv');
			expect(vendorBin).toBe(path.join(resources, 'vendor', 'bin'));
		} finally {
			Object.defineProperty(process, 'resourcesPath', { value: real, configurable: true });
		}
	});
});

describe('the window icon', () => {
	it('is left to the executable once packaged', () => {
		app.isPackaged = true;
		expect(appIconFile()).toBeUndefined();
	});

	it('is named from the checkout when there is no executable to carry it', () => {
		app.isPackaged = false;
		const named = appIconFile();
		expect(named).toBeDefined();
		expect(named).toContain(path.join('installer', 'icon.ico'));
	});
});

describe('the tray icon', () => {
	it('is the checkout s own picture from a checkout', () => {
		app.isPackaged = false;
		expect(trayIconFile()).toContain(path.join('installer', 'icon.ico'));
	});

	it('is looked for in the installer s resources once packaged, and is nothing when absent', () => {
		const was = process.resourcesPath;
		Object.defineProperty(process, 'resourcesPath', {
			value: path.join(__dirname, 'no-such-resources'),
			configurable: true
		});
		app.isPackaged = true;
		try {
			expect(trayIconFile()).toBeNull();
		} finally {
			Object.defineProperty(process, 'resourcesPath', { value: was, configurable: true });
		}
	});
});

describe('the drag addon', () => {
	it('comes out of the installer s own resources once packaged', () => {
		const was = process.resourcesPath;
		Object.defineProperty(process, 'resourcesPath', {
			value: path.join('C:', 'Program Files', 'Sift', 'resources'),
			configurable: true
		});
		app.isPackaged = true;
		try {
			expect(dragAddonFile()).toBe(
				path.join('C:', 'Program Files', 'Sift', 'resources', 'native', 'drag.node')
			);
		} finally {
			Object.defineProperty(process, 'resourcesPath', { value: was, configurable: true });
		}
	});

	it('comes out of the build directory from a checkout', () => {
		app.isPackaged = false;
		expect(dragAddonFile()).toContain(path.join('build', 'Release', 'drag.node'));
	});
});
