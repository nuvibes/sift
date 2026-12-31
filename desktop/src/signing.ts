// SPDX-License-Identifier: AGPL-3.0-or-later
/* Whether Windows requires every file server to sign what it sends (SMB signing), read for an
 * admin on this PC and changed only through Windows' own approval. Signing proves that nobody on
 * the network changed a file on its way; turning the requirement off is for a network somebody
 * trusts, and applies to the whole PC. */

import { BrowserWindow, dialog, ipcMain, session, type IpcMainInvokeEvent } from 'electron';
import { execFile } from 'node:child_process';
import * as path from 'node:path';

import { GET_SIGNING, KEEP_SIGNING_OFF, SET_SIGNING } from './channels';
import { isRemoteDrive, type DriveKindAsker } from './drives';
import { log } from './log';
import { originOf } from './originof';
import { askingFrame, pressedHere, type ReachCheck } from './verbs';

/** What Windows says now: `unknown` where it could not be asked. */
export type SigningState = 'required' | 'not_required' | 'unknown';

/** What became of a change asked: made and read back as asked; Windows' approval refused; the
 *  native question answered No; asked but read back otherwise (a policy, or a failure); turning it
 *  off asked with no password given again just before; or not asked at all (not this PC, not
 *  Windows, no press). */
export type SigningOutcome =
	'changed' | 'refused' | 'canceled' | 'not_held' | 'password' | 'unavailable';

export interface SigningReport {
	state: SigningState;
	/** Whether it was turned off FROM SIFT on this PC and is still off. */
	offFromSift: boolean;
	/** Whether somebody chose to keep it off, which ends the reminders until it is next turned off
	 *  from Sift. */
	keptOff: boolean;
	/** Whether any of the folders asked about is on a network share. */
	shares: boolean;
}

export interface SigningChange {
	outcome: SigningOutcome;
	/** What Windows says after it, read back: never what was asked. */
	state: SigningState;
}

/** Whether Sift turned it off on this PC, and whether somebody chose to keep it off: kept in the
 *  shell's own settings, both cleared whenever it reads as required. */
export interface SigningKept {
	signingOffFromSift: boolean;
	signingKeptOff: boolean;
}

export interface SigningMemory {
	read: () => SigningKept;
	keep: (changed: Partial<SigningKept>) => void;
}

/** The Sift on this PC's answer about the window's own session: whether its User is an admin,
 *  and when the password was last given on it (`GET /api/auth/again`). */
export interface Proof {
	admin: boolean;
	proved_at: number;
	seconds_ago: number;
}

/** Asks that, with the window's own session. Injected so a test answers it. */
export type ProofAsker = (origin: string) => Promise<Proof | null>;

/** Runs Windows PowerShell with one script and answers what it printed, or null. Injected so a
 *  test never starts one, and never changes this PC. */
export type Runner = (script: string, timeoutMs: number) => Promise<string | null>;

/** Asks the person in the main process's own dialog; true only for the button that turns it off. */
export type Confirm = (event: IpcMainInvokeEvent) => Promise<boolean>;

export interface SigningHooks {
	memory: SigningMemory;
	run?: Runner;
	confirm?: Confirm;
	platform?: NodeJS.Platform;
	driveKind?: DriveKindAsker;
	proof?: ProofAsker;
}

const READ_TIMEOUT_MS = 15_000;
/* Windows' approval waits for a person. */
const ELEVATE_TIMEOUT_MS = 180_000;
/** Folders looked at per question: a library has far fewer. */
const MOST_FOLDERS = 200;
/** How recently the password must have been given to turn signing off: just before the press. */
export const PROVED_WITHIN_SECONDS = 120;

/** Windows PowerShell by its whole path under System32, never found on PATH. */
export function windowsPowerShell(root: string | undefined = process.env.SystemRoot): string {
	const usable = root !== undefined && /^[A-Za-z]:\\[A-Za-z0-9 ._\\-]+$/.test(root);
	return path.win32.join(
		usable ? root : 'C:\\Windows',
		'System32',
		'WindowsPowerShell',
		'v1.0',
		'powershell.exe'
	);
}

function encoded(script: string): string {
	return Buffer.from(script, 'utf16le').toString('base64');
}

const READ_SCRIPT = [
	"$ErrorActionPreference = 'Stop'",
	'try {',
	'  if ((Get-SmbClientConfiguration).RequireSecuritySignature) { Write-Output "required" }',
	'  else { Write-Output "not_required" }',
	"} catch { Write-Output 'unknown' }"
].join('\n');

/* THE TWO COMMANDS, FIXED. True or false is the only choice, and it picks one of these two
 * constants: nothing from the page or the server reaches a command line. */
const TURN_ON =
	"$ErrorActionPreference = 'Stop'\n" +
	'try { Set-SmbClientConfiguration -RequireSecuritySignature $true -Force; exit 0 } catch { exit 1 }';
const TURN_OFF =
	"$ErrorActionPreference = 'Stop'\n" +
	'try { Set-SmbClientConfiguration -RequireSecuritySignature $false -Force; exit 0 } catch { exit 1 }';

/* Run one of them through Windows' own approval, every time; a refusal is said as `refused`. */
function elevateScript(on: boolean): string {
	return [
		'try {',
		`  $started = Start-Process -FilePath '${windowsPowerShell()}' -Verb RunAs -WindowStyle Hidden` +
			' -Wait -PassThru -ErrorAction Stop -ArgumentList' +
			` '-NoProfile','-NonInteractive','-EncodedCommand','${encoded(on ? TURN_ON : TURN_OFF)}'`,
		"  Write-Output ('exit ' + $started.ExitCode)",
		"} catch { Write-Output 'refused' }"
	].join('\n');
}

const powershell: Runner = (script, timeoutMs) =>
	new Promise((resolve) => {
		execFile(
			windowsPowerShell(),
			['-NoProfile', '-NonInteractive', '-EncodedCommand', encoded(script)],
			{ timeout: timeoutMs, windowsHide: true },
			(error, stdout) => resolve(error ? null : stdout)
		);
	});

/** What Windows says now. Needs no elevation. */
export async function signingState(run: Runner = powershell): Promise<SigningState> {
	const said = (await run(READ_SCRIPT, READ_TIMEOUT_MS))?.trim().split(/\r?\n/).pop()?.trim();
	return said === 'required' || said === 'not_required' ? said : 'unknown';
}

/** Ask Windows to change it, then read back what it IS. */
export async function changeSigning(on: boolean, run: Runner = powershell): Promise<SigningChange> {
	const answer = await run(elevateScript(on), ELEVATE_TIMEOUT_MS);
	const state = await signingState(run);
	if (answer === null || answer.includes('refused')) return { outcome: 'refused', state };
	return {
		outcome: state === (on ? 'required' : 'not_required') ? 'changed' : 'not_held',
		state
	};
}

/* Asked in the main process, before turning it off, so a page alone can never do it. */
const askInWindow: Confirm = async (event) => {
	const window = BrowserWindow.fromWebContents(event.sender);
	const options = {
		type: 'warning' as const,
		title: 'Turn signing off',
		message:
			'Turn off the signing requirement for every NAS or computer this device opens files from?',
		detail:
			'Signing stops other people on your network from changing files while Windows transfers them. Turning ' +
			'it off applies to the whole device, not only Sift, so only do this on a network you ' +
			"trust. Windows asks for your permission next. Turn signing back on when you're done.",
		buttons: ['Cancel', 'Turn signing off'],
		defaultId: 0,
		cancelId: 0,
		noLink: true
	};
	const { response } =
		window === null
			? await dialog.showMessageBox(options)
			: await dialog.showMessageBox(window, options);
	return response === 1;
};

function isProof(v: unknown): v is Proof {
	if (typeof v !== 'object' || v === null) return false;
	const o = v as Record<string, unknown>;
	return (
		typeof o.admin === 'boolean' && Number.isInteger(o.proved_at) && Number.isInteger(o.seconds_ago)
	);
}

/* The window's own session carries the question, so the answer is about the admin signed in
 * there; the password itself never passes through here. */
const askTheSift: ProofAsker = async (origin) => {
	try {
		const response = await session.defaultSession.fetch(`${origin}/api/auth/again`);
		if (!response.ok) return null;
		const answer: unknown = await response.json();
		return isProof(answer) ? answer : null;
	} catch {
		return null;
	}
};

/** Whether any of these folders is on a network share, a drive letter pointing at one included. */
async function anyShare(folders: unknown, ask: DriveKindAsker | undefined): Promise<boolean> {
	if (!Array.isArray(folders)) return false;
	const named = folders
		.filter((one): one is string => typeof one === 'string' && one !== '')
		.slice(0, MOST_FOLDERS);
	for (const folder of named) {
		if (await (ask === undefined ? isRemoteDrive(folder) : isRemoteDrive(folder, ask))) return true;
	}
	return false;
}

/** Wire the two verbs. Neither is offered to a page from another computer (`REMOTE_VERBS`). */
export function registerSigning(reachOf: ReachCheck, hooks: SigningHooks): void {
	const { memory, run = powershell, confirm = askInWindow, driveKind, proof = askTheSift } = hooks;
	const windows = (hooks.platform ?? process.platform) === 'win32';
	/* The proof a change has used, so one password turns signing off once. */
	let used: number | null = null;

	/* The live state, every time; the memory is cleared whenever it reads as required. */
	const settled = (state: SigningState): Omit<SigningReport, 'shares'> => {
		const kept = memory.read();
		if (state === 'required' && (kept.signingOffFromSift || kept.signingKeptOff)) {
			memory.keep({ signingOffFromSift: false, signingKeptOff: false });
		}
		const now = memory.read();
		const off = state === 'not_required';
		return {
			state,
			offFromSift: off && now.signingOffFromSift,
			keptOff: off && now.signingKeptOff
		};
	};

	/* Turning it off holds HERE, not in the page: the admin signed in to this window gave the
	 * password again just now, and that proof has not turned it off before. */
	const provedJustNow = async (url: string): Promise<boolean> => {
		const origin = originOf(url);
		if (origin === null) return false;
		const answer = await proof(origin);
		if (answer === null || !answer.admin || answer.proved_at === used) return false;
		if (answer.seconds_ago < 0 || answer.seconds_ago >= PROVED_WITHIN_SECONDS) return false;
		used = answer.proved_at;
		return true;
	};

	ipcMain.handle(GET_SIGNING, async (event, folders: unknown): Promise<SigningReport | null> => {
		if (askingFrame(event, reachOf, GET_SIGNING) === null || !windows) return null;
		const state = await signingState(run);
		return { ...settled(state), shares: await anyShare(folders, driveKind) };
	});

	/* Keep it off: the reminders end until it is next turned off from Sift. Takes nothing. */
	ipcMain.handle(KEEP_SIGNING_OFF, async (event): Promise<boolean> => {
		if (askingFrame(event, reachOf, KEEP_SIGNING_OFF) === null || !windows) return false;
		if (!pressedHere(event, 'smb_signing_kept_off')) return false;
		const now = settled(await signingState(run));
		if (!now.offFromSift) return false;
		memory.keep({ signingKeptOff: true });
		return true;
	});

	ipcMain.handle(SET_SIGNING, async (event, on: unknown): Promise<SigningChange> => {
		const unavailable: SigningChange = {
			outcome: 'unavailable',
			state: 'unknown'
		};
		const frame = askingFrame(event, reachOf, SET_SIGNING);
		if (frame === null || !windows) return unavailable;
		if (typeof on !== 'boolean') return unavailable;
		if (!pressedHere(event, 'smb_signing')) return unavailable;
		if (!on && !(await provedJustNow(frame.url))) {
			log.warning('smb_signing.refused', { why: 'no-fresh-password' });
			return { outcome: 'password', state: await signingState(run) };
		}
		if (!on && !(await confirm(event))) {
			return { outcome: 'canceled', state: await signingState(run) };
		}
		const change = await changeSigning(on, run);
		if (!on && change.state === 'not_required' && change.outcome === 'changed') {
			memory.keep({ signingOffFromSift: true, signingKeptOff: false });
		}
		settled(change.state);
		log.info('smb_signing.changed', { asked: on ? 'on' : 'off', ...change });
		return change;
	});
}

/** The scripts, for the tests that assert what this asks Windows to do. */
export const scripts = {
	read: READ_SCRIPT,
	on: TURN_ON,
	off: TURN_OFF,
	elevate: elevateScript
};
