import type { App } from 'electron';

import { log } from './log';

export const AT_SIGN_IN = '--hidden';

export const ENTRY_NAME = 'Sift';

export type LoginItemApi = Pick<
	App,
	'isPackaged' | 'getLoginItemSettings' | 'setLoginItemSettings'
>;

export interface StartWithWindows {
	read(): boolean | null;
	write(on: boolean): boolean | null;
}

export type Appearing = 'show' | 'tray' | 'taskbar';

export function howToAppear(startedAtSignIn: boolean, hasTray: boolean): Appearing {
	if (!startedAtSignIn) return 'show';
	return hasTray ? 'tray' : 'taskbar';
}

export function startedAtSignIn(argv: readonly string[]): boolean {
	return argv.includes(AT_SIGN_IN);
}

export function startWithWindows(
	api: LoginItemApi,
	executable: string,
	platform: NodeJS.Platform = process.platform
): StartWithWindows {
	const answerable = api.isPackaged && platform === 'win32';

	const read = (): boolean | null => {
		if (!answerable) return null;
		try {
			return api.getLoginItemSettings({ path: executable, args: [AT_SIGN_IN] })
				.executableWillLaunchAtLogin;
		} catch (error) {
			log.warning('startup.read_failed', { reason: (error as Error).message });
			return null;
		}
	};

	const write = (on: boolean): boolean | null => {
		if (!answerable) return null;
		try {
			if (on) {
				// quirk: Windows skips a start-up value somebody disabled in Task Manager unless enabled is written with it
				api.setLoginItemSettings({
					openAtLogin: true,
					path: executable,
					args: [AT_SIGN_IN],
					name: ENTRY_NAME,
					enabled: true
				});
			} else {
				const names = new Set([ENTRY_NAME]);
				const found = api.getLoginItemSettings({ path: executable, args: [AT_SIGN_IN] });
				for (const item of found.launchItems ?? []) {
					if (item.scope === 'user' && samePath(item.path, executable)) names.add(item.name);
				}
				for (const name of names) {
					api.setLoginItemSettings({ openAtLogin: false, path: executable, name });
				}
			}
		} catch (error) {
			log.warning('startup.write_failed', { on, reason: (error as Error).message });
		}
		return read();
	};

	return { read, write };
}

// quirk: Windows start-up values may hold the program path in quotes, and its paths ignore case
function samePath(a: string, b: string): boolean {
	const bare = (one: string) => one.replace(/^"|"$/g, '').toLowerCase();
	return bare(a) === bare(b);
}
