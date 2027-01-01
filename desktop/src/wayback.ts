import { app, dialog, shell } from 'electron';

import { startFacts } from './facts';
import { refuseLocation } from './firstrun';
import { find, holdsLibrary } from './libraries';
import { log } from './log';
import { bundleLogs, type Bundled } from './logbundle';
import { bundlePaths } from './paths';
import { locations, type DesktopSettings } from './settings';

const HOLD = 'Start with those features off';
const LOG = 'Download log';
const AGAIN = 'Start again';
const CHOOSE = 'Choose another folder';
const QUIT = 'Quit';

export const NEVER_STARTED = new Set([0xc0000043, 0xc0000135, 0xc0000139, 0xc000007b, 0xc0000142]);
export const FAULTED = new Set([0xc0000005, 0xc0000409, 0xc000001d]);

export const ISSUES = 'github.com/nuvibes/sift/issues';

export function whatItMeans(code: number | null): string {
	const status = code === null ? null : code >>> 0;
	if (status !== null && NEVER_STARTED.has(status)) {
		return "Sift couldn't start because a file it needs is in use or missing. Install Sift again to fix this. ";
	}
	if (status !== null && FAULTED.has(status)) {
		return "One of Sift's components crashed. Starting with facial recognition, Smart Search and watermark recognition turned off often fixes this. ";
	}
	return '';
}

export async function libraryMissing(settings: DesktopSettings): Promise<string | null> {
	if (settings.mode !== 'standalone' || settings.dataDir === null) return null;
	const where = locations(settings);
	const opened = find(settings.libraries, where.dataDir) !== null;
	if (opened && !holdsLibrary(where.dataDir))
		return `${where.dataDir} doesn't contain a Sift library.`;
	return refuseLocation(where);
}

export interface WayBack {
	offer(message: string, detail: string, crashed?: boolean, code?: number | null): void;
	holding(): boolean;
	started(): void;
	archive(name: string): Promise<Bundled>;
}

export interface Ways {
	settings: () => DesktopSettings;
	save: (next: DesktopSettings) => void;
	startAgain: () => void;
}

export function wayBack(ways: Ways): WayBack {
	let holding = false;
	let saved = '';

	function saveFolder(settings: DesktopSettings): string {
		if (settings.downloadDir) return settings.downloadDir;
		try {
			return app.getPath('downloads');
		} catch {
			return app.getPath('userData');
		}
	}

	async function makeLogArchive(name?: string): Promise<Bundled> {
		const settings = ways.settings();
		const { python } = bundlePaths();
		const made = await bundleLogs({
			python,
			appLogs: app.getPath('userData'),
			libraryLogs: settings.mode === 'standalone' ? locations(settings).dataDir : null,
			facts: startFacts(python, holding),
			into: saveFolder(settings),
			...(name === undefined ? {} : { name })
		});
		if (made.ok) log.info('shell.log_downloaded', { file: made.file });
		else log.error('shell.log_download_failed', { reason: made.reason });
		return made;
	}

	async function downloadLog(again: () => Promise<void>): Promise<void> {
		const made = await makeLogArchive();
		if (made.ok) {
			saved = `\n\nYour log is saved as ${made.file}.`;
			await again();
			shell.showItemInFolder(made.file);
			return;
		}
		dialog.showMessageBoxSync({
			type: 'error',
			title: 'Sift',
			message: "Sift couldn't create the log file",
			detail: made.reason,
			buttons: ['OK'],
			noLink: true
		});
		await again();
	}

	function ask(message: string, said: string, buttons: string[]): string | undefined {
		const detail = `${said}${saved}`;
		saved = '';
		return buttons[
			dialog.showMessageBoxSync({
				type: 'error',
				title: 'Sift closed unexpectedly',
				message,
				detail,
				buttons,
				defaultId: 0,
				cancelId: buttons.length - 1,
				noLink: true
			})
		];
	}

	function offerThePlace(missing: string, again: () => Promise<void>): void {
		const settings = ways.settings();
		const chosen = ask(
			`Sift can't open your library at ${locations(settings).dataDir}`,
			`${missing}\n\nIf your library is on a drive that isn't connected, connect it and ` +
				`click ${AGAIN}. If you moved your library, click ${CHOOSE} and select its new ` +
				"folder. If the folder doesn't contain a library, Sift creates a new, empty one. Your old " +
				"library doesn't change.",
			[AGAIN, CHOOSE, LOG, QUIT]
		);
		if (chosen === CHOOSE) {
			ways.save({ ...settings, dataDir: null, cacheDir: null });
			ways.startAgain();
		} else if (chosen === AGAIN) ways.startAgain();
		else if (chosen === LOG) void downloadLog(again);
		else app.quit();
	}

	function offerTheFix(
		message: string,
		detail: string,
		crashed: boolean,
		code: number | null
	): void {
		const holdOffered = crashed && !holding;
		const offered = holdOffered
			? "You can start Sift with facial recognition, Smart Search and watermark recognition turned off. This only applies once and doesn't change your settings. "
			: '';
		const chosen = ask(
			message,
			`${detail}\n\n${whatItMeans(code)}${offered}If this keeps happening, download the log and attach it to an issue at ${ISSUES}.`,
			[...(holdOffered ? [HOLD] : []), LOG, QUIT]
		);
		if (chosen === HOLD) {
			holding = true;
			ways.startAgain();
		} else if (chosen === LOG) void downloadLog(() => offer(message, detail, crashed, code));
		else app.quit();
	}

	function offer(
		message: string,
		detail: string,
		crashed = false,
		code: number | null = null
	): Promise<void> {
		log.error('shell.stopped', { message });
		const missing = crashed ? libraryMissing(ways.settings()) : Promise.resolve(null);
		return missing.then((reason) => {
			if (reason === null) offerTheFix(message, detail, crashed, code);
			else offerThePlace(reason, () => offer(message, detail, crashed, code));
		});
	}

	function started(): void {
		if (!holding) return;
		log.info('backend.optional_held', {});
		void dialog.showMessageBox({
			type: 'info',
			title: 'Sift',
			message:
				'Sift started with facial recognition, Smart Search and watermark recognition turned off',
			detail: 'This only applies until you restart Sift.',
			buttons: ['OK'],
			noLink: true
		});
	}

	return {
		offer,
		holding: () => holding,
		started,
		archive: (name) => makeLogArchive(name)
	};
}
