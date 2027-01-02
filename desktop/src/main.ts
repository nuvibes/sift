import { app, dialog, net, session, shell, type BrowserWindow, type Tray } from 'electron';
import * as fs from 'node:fs';

import type { Settled } from '../../shared/bridge';

import { clearFetchedFiles } from './assets';
import { Backend, BackendStartError, ORIGIN as LOCAL_ORIGIN, PORT } from './backend';
import { openDoor, registerDoor, tellStart, throughTheDoor } from './door';
import {
	firstRunRoute,
	offeredDataLocation,
	pickDataLocation,
	refuseLocation,
	suggestedDataLocation
} from './firstrun';
import { isWebAddress, openIn } from './browsers';
import {
	adoptDatabase,
	find as findLibrary,
	forgotten,
	inspectDatabase,
	nameFor,
	openingAtStart,
	planForDatabase,
	remembered,
	sameFolder,
	takeSwitchNote,
	unmakeEmpty,
	type DatabasePlan
} from './libraries';
import { firewallState, openFirewall } from './firewall';
import { OLDER_FROM_AFAR, pickDatabaseFile, refusalForFile, settleSchema } from './library-reading';
import { StartFrame } from './opening';
import { log, tail as tailShellLog } from './log';
import { registerLogArchive } from './logbundle';
import { saveWithoutAsking } from './saving';
import { guardPermissions } from './permissions';
import { Popout, registerPopout } from './popout';
import { registerWindowStage } from './stage';
import { machineName } from './machine';
import {
	isTrusted,
	looksLikeSift,
	normaliseOrigin,
	plainHttpRefusal,
	reachOf,
	shareAddress
} from './origins';
import { trayIconFile, type DataLocations } from './paths';
import { load, locations, mayShare, save, withoutMode, type DesktopSettings } from './settings';
import { shareBook, withoutServer } from './shareask';
import { showInTray, whatClosingDoes } from './tray';
import { declareShellScheme, serveShellPages, SHELL_ORIGIN } from './shellpage';
import { answerSmokeRun } from './smoke';
import { openShellLink, type Deferred, type LastMove, type ShellLink } from './shelllink';
import { howToAppear, startedAtSignIn, startWithWindows } from './startup';
import { move, refuse as refuseStorageFolder, StorageSizes, type MoveResult } from './storage';
import { recordForUninstaller } from './uninstall';
import { feedAddress, type UpdateOutcome } from './update';
import {
	installNewer,
	networkAddress,
	registerVerbs,
	type LibraryList,
	type ReachCheck,
	type Sharing
} from './verbs';
import { wayBack } from './wayback';
import { createWindow } from './window';

const DEV_ORIGIN = 'http://localhost:5173';
const isDevShell = process.argv.includes('--dev');

declareShellScheme();

let settings: DesktopSettings = load();
function keepSettings(changed: Partial<DesktopSettings>): void {
	settings = { ...settings, ...changed };
	save(settings);
}
let backend: Backend | null = null;
let shellLink: ShellLink | null = null;
let mainWindow: BrowserWindow | null = null;
const popout = new Popout({
	places: () => settings.popoutPlaces,
	keep: (places) => keepSettings({ popoutPlaces: places }),
	canvas: () => frame.look.canvas,
	main: () => mainWindow
});

let tray: Tray | null = null;

let quitting = false;

let signInStart = startedAtSignIn(process.argv);

let liveSharing = false;

const crashDialog = wayBack({
	settings: () => settings,
	save: (next) => {
		settings = next;
		save(settings);
	},
	startAgain: () => void advanceFirstRun()
});

const startedAt = Date.now();
let shownOnce = false;

const frame = new StartFrame(startedAt);

if (
	answerSmokeRun(
		process.argv,
		(line) => void process.stdout.write(line),
		(n) => app.exit(n)
	)
) {
} else if (!app.requestSingleInstanceLock()) {
	app.quit();
} else {
	app.on('second-instance', () => {
		showMainWindow();
	});
	void main();
}

async function main(): Promise<void> {
	await app.whenReady();
	log.info('shell.started', {
		version: app.getVersion(),
		packaged: app.isPackaged,
		mode: settings.mode ?? 'not chosen',
		uptime_ms: Math.round(process.uptime() * 1000)
	});

	clearFetchedFiles();
	serveShellPages();

	const trust: ReachCheck = (url) => {
		if (url.startsWith(SHELL_ORIGIN)) return 'local';
		if (isDevShell) return url.startsWith(DEV_ORIGIN) ? 'local' : null;
		return reachOf(settings, url);
	};
	registerLogArchive(trust, crashDialog.archive);
	guardPermissions(session.defaultSession, (url) => trust(url) !== null);
	registerWindowStage(trust, frame.drawn);
	registerPopout(trust, popout);
	registerDoor();
	registerVerbs(trust, {
		feedUrl: () => settings.feedUrl,
		shares: shareBook(
			() => settings.allowedShares,
			(allowedShares) => keepSettings({ allowedShares })
		),
		servers: {
			remember: rememberServer,
			last: () => settings.lastServer,
			problem: () => connectProblem,
			saved: () => settings.servers,
			forget: forgetServer
		},
		sharing: {
			read: (): Sharing => ({
				enabled: settings.shareOnNetwork,
				live: liveSharing,
				mode: settings.mode,
				address: shareAddress(networkAddress(), PORT),
				port: PORT
			}),
			write: writeSharing
		},
		links: {
			chosen: () => settings.browser,
			choose: (id: string | null) => {
				keepSettings({ browser: id });
			}
		},
		downloads: {
			folder: () => settings.downloadDir ?? app.getPath('downloads'),
			chosen: () => settings.downloadDir,
			choose: (dir: string | null) => {
				keepSettings({ downloadDir: dir });
			}
		},
		storage: {
			read: async () => storageSizes.read(locations(settings)),
			move: moveFolders,
			forget: forgetMode
		},
		port: PORT,
		titleBarHeight: TITLE_BAR_HEIGHT,
		setup: {
			mode: async (chosen) => {
				keepSettings({ mode: chosen });
				await advanceFirstRun();
				return { ok: true, refusal: null };
			},
			suggested: async () => {
				const offered = await offeredDataLocation();
				return {
					path: offered.locations.dataDir,
					existing: offered.existing
				};
			},
			library: async (pick, told) => {
				const chosen = pick ? await pickDataLocation() : (await offeredDataLocation()).locations;
				if (chosen === null) return { ok: false, refusal: null };
				told('checking');
				const problem = await refuseLocation(chosen);
				if (problem !== null) return { ok: false, refusal: problem };
				keepSettings({ dataDir: chosen.dataDir, cacheDir: chosen.cacheDir });
				told('starting');
				await advanceFirstRun();
				return { ok: true, refusal: null };
			},
			back: async () => {
				await backend?.stop();
				backend = null;
				forgetMode();
				await advanceFirstRun();
				return { ok: true, refusal: null };
			}
		},
		stopForUpdate: async () => {
			await backend?.stop();
		},
		restart: restartApp,
		signing: {
			read: () => settings,
			keep: keepSettings
		},
		closing: {
			keepRunning: () => settings.keepRunningWhenClosed,
			keep: (on: boolean) => {
				keepSettings({ keepRunningWhenClosed: on });
				dressTheTray();
			}
		},
		startup: startWithWindows(app, process.execPath),
		libraries: {
			list: libraryList,
			open: openLibrary,
			add: addLibrary,
			forget: (dataDir: string) => {
				settings = {
					...settings,
					libraries: forgotten(settings.libraries, dataDir)
				};
				save(settings);
				return libraryList();
			}
		}
	});

	dressTheTray();

	saveWithoutAsking(() => settings.downloadDir ?? app.getPath('downloads'));

	mainWindow = createWindow({
		canvas: frame.look.canvas,
		titleBarHeight: TITLE_BAR_HEIGHT,
		openOutside,
		staysInside: (url) => (isDevShell ? url.startsWith(DEV_ORIGIN) : isTrusted(settings, url)),
		whatClosingDoes: () => whatClosingDoes(settings.keepRunningWhenClosed, quitting),
		closed: () => {
			mainWindow = null;
		}
	});
	popout.follow(mainWindow);
	const window = mainWindow;
	if (!signInStart) {
		const { dataDir } = openingAtStart(locations(settings).dataDir) ?? locations(settings);
		const answerable =
			!isDevShell && settings.mode === 'standalone' && firstRunRoute(settings) === null;
		const known = findLibrary(settings.libraries, dataDir) !== null;
		const kind = openDoor(
			{ answerable, dataDir, known },
			() => frame.page,
			session.defaultSession.cookies
		);
		frame.open(window, SHELL_ORIGIN, kind, () => {
			if (shownOnce) return false;
			reveal(window, true);
			return true;
		});
	}
	await advanceFirstRun();
}

async function loadPage(window: BrowserWindow, address: string): Promise<void> {
	await window.loadURL(address);
	frame.loaded(address, SHELL_ORIGIN);
}

function dressTheTray(): void {
	if (settings.keepRunningWhenClosed && tray === null) {
		tray = showInTray(trayIconFile(), {
			open: () => {
				showMainWindow();
			},
			quit: () => {
				app.quit();
			}
		});
		return;
	}
	if (!settings.keepRunningWhenClosed && tray !== null) {
		tray.destroy();
		tray = null;
	}
}

function reveal(window: BrowserWindow, needsSomebody: boolean): void {
	const how = needsSomebody ? 'show' : howToAppear(signInStart, tray !== null);
	signInStart = false;
	if (!shownOnce) {
		shownOnce = true;
		const frameShown = { frame: frame.framed, uptime_ms: Math.round(process.uptime() * 1000) };
		log.info('window.first_shown', { how, after_ms: Date.now() - startedAt, ...frameShown });
	} else if (frame.takeShown() && how === 'show') return;
	if (how === 'tray') return;
	if (how === 'taskbar') window.minimize();
	else window.show();
}

function showMainWindow(): void {
	const window = mainWindow;
	if (window === null) return;
	if (window.isMinimized()) window.restore();
	window.show();
	window.focus();
}

function forgetMode(): void {
	settings = withoutMode(settings);
	save(settings);
}

async function writeSharing(on: boolean): Promise<void> {
	if (!mayShare(settings.mode)) {
		log.warning('sharing.refused', { mode: settings.mode });
		return;
	}
	keepSettings({ shareOnNetwork: on });

	if (backend === null) {
		liveSharing = on;
		return;
	}

	const took = await backend.listenOnNetwork(on);
	liveSharing = took ? on : !on;
}

async function moveFolders(
	target: string,
	report: (copied: number, total: number) => void
): Promise<MoveResult> {
	if (backend === null) {
		return {
			ok: false,
			reason: "Sift isn't running a library on this device."
		};
	}
	await backend.stop();
	const outcome = await move(
		locations(settings),
		target,
		(progress) => report(progress.copied, progress.total),
		({ dataDir, cacheDir }) => {
			const moved = { ...settings, dataDir, cacheDir };
			save(moved);
			settings = moved;
		}
	);
	if (outcome.ok) recordForUninstaller(locations(settings));
	await startBackend();
	return outcome;
}

const NOT_RUNNING_HERE: Settled = {
	ok: false,
	refusal: "The Sift app on the computer running Sift doesn't have a library open."
};

let lastMove: LastMove | null = null;
const storageSizes = new StorageSizes();

async function sharingFromAfar(on: boolean): Promise<Deferred<Settled>> {
	if (backend === null || !mayShare(settings.mode)) return { answer: NOT_RUNNING_HERE };
	return { answer: { ok: true, refusal: null }, after: () => writeSharing(on) };
}

async function moveFromAfar(folder: string): Promise<Deferred<Settled>> {
	if (backend === null) return { answer: NOT_RUNNING_HERE };
	const refusal = await refuseStorageFolder(locations(settings), folder);
	if (refusal !== null) return { answer: { ok: false, refusal } };
	return {
		answer: { ok: true, refusal: null },
		after: async () => {
			const outcome = await moveFolders(folder, () => {});
			lastMove = outcome.ok
				? { ok: true, refusal: null, left: outcome.left }
				: { ok: false, refusal: outcome.reason, left: [] };
			log.info('storage.moved_for_another_computer', { ok: outcome.ok });
		}
	};
}

function updateFromAfar(): Promise<Deferred<UpdateOutcome>> {
	return new Promise((settle) => {
		let stopped = false;
		const beforeLaunch = (version: string) =>
			new Promise<void>((carryOn) => {
				settle({ answer: { ok: true, version }, after: async () => carryOn() });
			}).then(async () => {
				stopped = true;
				await backend?.stop();
			});
		installNewer(feedAddress(settings.feedUrl), beforeLaunch, { silent: true })
			.catch((): UpdateOutcome => ({ ok: false, reason: 'failed' }))
			.then(async (outcome) => {
				settle({ answer: outcome });
				if (!outcome.ok && stopped) await startBackend().catch((err) => showStartFailure(err));
			});
	});
}

async function openLibraryFromAfar(dataDir: string): Promise<Deferred<Settled>> {
	const known = findLibrary(settings.libraries, dataDir);
	if (known === null) {
		return { answer: { ok: false, refusal: "You haven't opened that library in Sift before." } };
	}
	if (backend === null) return { answer: NOT_RUNNING_HERE };
	const target: DataLocations = { dataDir: known.dataDir, cacheDir: known.cacheDir };
	if (sameFolder(locations(settings).dataDir, target.dataDir)) {
		return { answer: { ok: false, refusal: 'That library is already open.' } };
	}
	const refusal = await settleSchema(target, true, false, true);
	if (refusal !== undefined) return { answer: { ok: false, refusal: refusal ?? OLDER_FROM_AFAR } };
	return {
		answer: { ok: true, refusal: null },
		after: async () => {
			const done = await restartOn(target);
			if (!done.ok) log.warning('library.switch_refused', { refusal: done.refusal ?? '' });
		}
	};
}

async function restartApp(): Promise<void> {
	await backend?.stop();
	app.relaunch();
	app.quit();
}

async function advanceFirstRun(): Promise<void> {
	const window = mainWindow;
	if (window === null) return;

	const asking = firstRunRoute(settings);
	if (asking !== null) {
		await loadPage(window, `${SHELL_ORIGIN}${asking}`);
		reveal(window, true);
		return;
	}

	recordForUninstaller(settings.mode === 'standalone' ? locations(settings) : null);

	try {
		const target = await prepareTarget();
		if (target === LOCAL_ORIGIN)
			await throughTheDoor(LOCAL_ORIGIN, frame.gone, locations(settings).dataDir);
		await loadPage(window, target);
		reveal(window, false);
	} catch (err) {
		if (settings.mode === 'client' && !(err instanceof BackendStartError)) {
			connectProblem = `Sift couldn't connect to ${settings.lastServer ?? 'the saved address'}. ${
				err instanceof Error ? err.message : String(err)
			}`;
			await loadPage(window, `${SHELL_ORIGIN}/connect`);
			reveal(window, true);
			return;
		}
		frame.failed();
		showStartFailure(err);
	}
}

function openOutside(url: string): void {
	if (!isWebAddress(url)) return;
	const chosen = settings.browser;
	if (chosen !== null && openIn(chosen, url)) return;
	void shell.openExternal(url);
}

async function prepareTarget(): Promise<string> {
	if (isDevShell) {
		await startBackend();
		await requireSignIn(LOCAL_ORIGIN);
		return DEV_ORIGIN;
	}

	if (settings.mode === 'client') {
		const origin = settings.lastServer ?? settings.servers[0]?.origin ?? null;
		const normalised = origin === null ? null : normaliseOrigin(origin);
		if (normalised === null) return `${SHELL_ORIGIN}/connect`;
		keepSettings({ lastServer: normalised });
		const insecure = plainHttpRefusal(normalised);
		if (insecure !== null) {
			connectProblem = insecure;
			return `${SHELL_ORIGIN}/connect`;
		}
		const refusal = await answersAsSift(normalised);
		if (refusal !== null) {
			connectProblem = `Sift couldn't connect to ${normalised}. ${refusal}`;
			return `${SHELL_ORIGIN}/connect`;
		}
		connectProblem = null;
		return normalised;
	}

	await startOnTheOpeningLibrary();
	await requireSignIn(LOCAL_ORIGIN);
	return LOCAL_ORIGIN;
}

async function startOnTheOpeningLibrary(): Promise<void> {
	const last = settings;
	const opening = openingAtStart(locations(last).dataDir);
	if (opening === null || sameFolder(opening.dataDir, locations(last).dataDir)) {
		await startBackend();
		return;
	}
	settings = { ...last, dataDir: opening.dataDir, cacheDir: opening.cacheDir };
	try {
		await startBackend();
		recordForUninstaller(locations(settings));
	} catch (err) {
		log.warning('library.opening_refused', {
			reason: err instanceof Error ? err.message : String(err)
		});
		await backend?.stop().catch(() => undefined);
		settings = last;
		await startBackend();
	}
}

async function rememberServer(typed: string): Promise<string | null> {
	const normalised = normaliseOrigin(typed);
	if (normalised === null) {
		return "That isn't a valid address. Enter one like http://192.168.1.20:5171.";
	}
	const insecure = plainHttpRefusal(normalised);
	if (insecure !== null) return insecure;
	const reachable = await answersAsSift(normalised);
	if (reachable !== null) return reachable;

	const already = settings.servers.some((server) => server.origin === normalised);
	settings = {
		...settings,
		lastServer: normalised,
		servers: already
			? settings.servers
			: [...settings.servers, { label: normalised, origin: normalised }]
	};
	save(settings);
	connectProblem = null;
	await mainWindow?.loadURL(normalised);
	return null;
}

let connectProblem: string | null = null;

function forgetServer(origin: string): { label: string; origin: string }[] {
	const normalised = normaliseOrigin(origin) ?? origin;
	settings = {
		...settings,
		servers: settings.servers.filter((server) => server.origin !== normalised),
		allowedShares: withoutServer(settings.allowedShares, normalised),
		lastServer: settings.lastServer === normalised ? null : settings.lastServer
	};
	save(settings);
	return settings.servers;
}

async function answersAsSift(origin: string): Promise<string | null> {
	try {
		const response = await net.fetch(`${origin}/health`, {
			signal: AbortSignal.timeout(10_000)
		});
		const body = await response.text();
		return looksLikeSift(response.status, response.headers, body);
	} catch {
		return "Sift couldn't connect to that address. Check that the computer running Sift is on and that the address is correct.";
	}
}

function libraryList(): LibraryList {
	return {
		current: backend === null ? null : locations(settings).dataDir,
		libraries: settings.libraries.map((one) => ({
			dataDir: one.dataDir,
			cacheDir: one.cacheDir,
			name: one.name,
			lastOpened: one.lastOpened
		}))
	};
}

async function openLibrary(dataDir: string): Promise<Settled> {
	const known = findLibrary(settings.libraries, dataDir);
	if (known === null)
		return { ok: false, refusal: "You haven't opened that library in Sift before." };
	return switchTo({ dataDir: known.dataDir, cacheDir: known.cacheDir }, { mustBeThere: true });
}

async function addLibrary(): Promise<Settled> {
	const chosen = await pickDatabaseFile();
	if (chosen === null) return { ok: false, refusal: null };
	const plan = planForDatabase(chosen, settings.libraries);
	if (plan.kind === 'refused') return { ok: false, refusal: plan.refusal };
	if (plan.kind === 'adopt') return adoptAndOpen(plan);
	const problem = await refuseLocation(plan.locations);
	if (problem !== null) return { ok: false, refusal: problem };
	return switchTo(plan.locations);
}

async function adoptAndOpen(plan: Extract<DatabasePlan, { kind: 'adopt' }>): Promise<Settled> {
	if (backend === null) {
		return {
			ok: false,
			refusal: "Sift isn't running a library on this device."
		};
	}
	const report = await inspectDatabase(plan.source);
	const refusal = refusalForFile(report);
	if (refusal !== undefined) return { ok: false, refusal };

	if (fs.existsSync(plan.root)) {
		return {
			ok: false,
			refusal: `A folder called ${plan.stem} already exists in the same location. To open the library in it, choose the sift.sqlite3 file in its data folder.`
		};
	}

	const older = report.verdict === 'older';
	const MAKE = 0;
	const chosen = await dialog.showMessageBox({
		type: older ? 'warning' : 'question',
		title: 'Open this database?',
		message: `Sift creates a library folder called ${plan.stem} in the same location as this file.`,
		detail:
			"Sift copies the database to that folder and opens the copy, so the original doesn't " +
			'change.' +
			(older
				? ' This database is from an older version of Sift. Opening the copy upgrades it, so ' +
					"older versions of Sift can't open the copy. Sift saves a backup first."
				: ''),
		buttons: [older ? 'Upgrade and open' : 'Create folder and open', 'Cancel'],
		defaultId: MAKE,
		cancelId: 1,
		noLink: true
	});
	if (chosen.response !== MAKE) return { ok: false, refusal: null };

	const problem = await refuseLocation(plan.locations);
	if (problem !== null) {
		unmakeEmpty(plan.root, plan.locations);
		return { ok: false, refusal: problem };
	}
	const made = await adoptDatabase(plan.source, plan.locations);
	if (made === null) {
		unmakeEmpty(plan.root, plan.locations);
		return {
			ok: false,
			refusal: "Sift couldn't copy that database to a new library folder, so it didn't open it."
		};
	}
	log.info('library.adopted', { from: plan.source, into: made });
	return switchTo(plan.locations, { mustBeThere: true, agreed: true });
}

async function switchTo(
	target: DataLocations,
	{ mustBeThere = false, agreed = false }: { mustBeThere?: boolean; agreed?: boolean } = {}
): Promise<Settled> {
	if (backend === null) {
		return {
			ok: false,
			refusal: "Sift isn't running a library on this device."
		};
	}
	const open = locations(settings);
	if (sameFolder(open.dataDir, target.dataDir)) return { ok: true, refusal: null };

	const refusal = await settleSchema(target, mustBeThere, agreed);
	if (refusal !== undefined) return { ok: false, refusal };
	return restartOn(target);
}

async function restartOn(target: DataLocations): Promise<Settled> {
	if (backend === null) {
		return {
			ok: false,
			refusal: "This device doesn't have a library open."
		};
	}
	await backend.stop();
	const before = settings;
	settings = {
		...settings,
		dataDir: target.dataDir,
		cacheDir: target.cacheDir
	};
	try {
		await startBackend();
	} catch (err) {
		log.warning('library.switch_failed', {
			library: target.dataDir,
			reason: err instanceof Error ? err.message : String(err)
		});
		settings = before;
		await startBackend().catch(() => showStartFailure(err));
		return {
			ok: false,
			refusal: `Sift couldn't open that library. ${err instanceof Error ? err.message : String(err)}`
		};
	}

	save(settings);
	recordForUninstaller(locations(settings));
	log.info('library.switched', { from: before.dataDir ?? '', library: target.dataDir });
	await requireSignIn(LOCAL_ORIGIN);
	await mainWindow?.loadURL(LOCAL_ORIGIN);
	return { ok: true, refusal: null };
}

function takeOverRestart(): boolean {
	const target = takeSwitchNote(locations(settings).dataDir);
	if (target === null) return false;
	void switchTheServerAsked(target);
	return true;
}

async function switchTheServerAsked(target: DataLocations): Promise<void> {
	log.info('library.switch_asked_by_server', {});
	const problem = await refuseLocation(target);
	const outcome = problem === null ? await restartOn(target) : { ok: false, refusal: problem };
	if (outcome.ok) return;
	log.warning('library.switch_refused', { refusal: outcome.refusal ?? '' });
	if (problem !== null) {
		await startBackend().catch((err) => showStartFailure(err));
		await requireSignIn(LOCAL_ORIGIN);
		await mainWindow?.loadURL(LOCAL_ORIGIN);
	}
}

async function startBackend(): Promise<void> {
	liveSharing = settings.shareOnNetwork;
	shellLink ??= await openShellLink({
		machine: () => machineName(),
		startup: startWithWindows(app, process.execPath),
		sharing: () => ({
			enabled: settings.shareOnNetwork,
			live: liveSharing,
			address: shareAddress(networkAddress(), PORT),
			port: PORT
		}),
		firewall: () => firewallState(PORT),
		openFirewall: (scope) => openFirewall(PORT, undefined, scope),
		setSharing: sharingFromAfar,
		storage: async () => ({ ...storageSizes.read(locations(settings)), lastMove }),
		moveStorage: moveFromAfar,
		update: updateFromAfar,
		log: (lines) => tailShellLog(lines),
		libraries: libraryList,
		openLibrary: openLibraryFromAfar
	});
	backend = new Backend(
		locations(settings),
		(reason, crashed, code) => {
			crashDialog.offer('Sift closed unexpectedly', reason, crashed, code);
		},
		liveSharing,
		takeOverRestart,
		feedAddress(settings.feedUrl),
		shellLink,
		crashDialog.holding(),
		(check) => tellStart(frame.page, check)
	);
	const began = Date.now();
	try {
		await backend.start();
	} catch (err) {
		log.error('backend.start_failed', {
			library: locations(settings).dataDir,
			reason: err instanceof Error ? err.message : String(err)
		});
		throw err;
	}
	log.info('backend.started', {
		library: locations(settings).dataDir,
		port: PORT,
		network: liveSharing,
		took_ms: Date.now() - began
	});
	crashDialog.started();
	settings = {
		...settings,
		libraries: remembered(settings.libraries, locations(settings), Date.now())
	};
	save(settings);
}

const SESSION_COOKIES = ['sift_session', '__Host-sift_session'] as const;

async function requireSignIn(origin: string): Promise<void> {
	for (const name of SESSION_COOKIES) await session.defaultSession.cookies.remove(origin, name);
}

const TITLE_BAR_HEIGHT = 36;

function showStartFailure(err: unknown): void {
	log.error('shell.start_failed', { error: err instanceof Error ? err.message : String(err) });
	if (err instanceof BackendStartError) {
		crashDialog.offer(err.message, err.detail, err.crashed, err.code);
		return;
	}
	crashDialog.offer(
		"Sift couldn't start",
		err instanceof Error ? `${err.message}\n\n${err.stack ?? ''}` : String(err)
	);
}

app.on('window-all-closed', () => {
	void (async () => {
		await backend?.stop();
		app.quit();
	})();
});

app.on('before-quit', () => {
	if (!quitting) log.info('shell.quitting', {});
	quitting = true;
	void backend?.stop();
});
