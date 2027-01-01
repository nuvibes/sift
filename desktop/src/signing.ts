// SPDX-License-Identifier: AGPL-3.0-or-later

import { BrowserWindow, dialog, ipcMain, session, type IpcMainInvokeEvent } from 'electron';
import { execFile } from 'node:child_process';
import * as path from 'node:path';

import { GET_SIGNING, KEEP_SIGNING_OFF, SET_SIGNING } from './channels';
import { isRemoteDrive, type DriveKindAsker } from './drives';
import { log } from './log';
import { originOf } from './originof';
import { askingFrame, pressedHere, type ReachCheck } from './verbs';

export type SigningState = 'required' | 'not_required' | 'unknown';

export type SigningOutcome =
	'changed' | 'refused' | 'canceled' | 'not_held' | 'password' | 'unavailable';

export interface SigningReport {
	state: SigningState;
	offFromSift: boolean;
	keptOff: boolean;
	shares: boolean;
}

export interface SigningChange {
	outcome: SigningOutcome;
	state: SigningState;
}

export interface SigningKept {
	signingOffFromSift: boolean;
	signingKeptOff: boolean;
}

export interface SigningMemory {
	read: () => SigningKept;
	keep: (changed: Partial<SigningKept>) => void;
}

export interface Proof {
	admin: boolean;
	proved_at: number;
	seconds_ago: number;
}

export type ProofAsker = (origin: string) => Promise<Proof | null>;

export type Runner = (script: string, timeoutMs: number) => Promise<string | null>;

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
const ELEVATE_TIMEOUT_MS = 180_000;
const MOST_FOLDERS = 200;
export const PROVED_WITHIN_SECONDS = 120;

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

const TURN_ON =
	"$ErrorActionPreference = 'Stop'\n" +
	'try { Set-SmbClientConfiguration -RequireSecuritySignature $true -Force; exit 0 } catch { exit 1 }';
const TURN_OFF =
	"$ErrorActionPreference = 'Stop'\n" +
	'try { Set-SmbClientConfiguration -RequireSecuritySignature $false -Force; exit 0 } catch { exit 1 }';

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

export async function signingState(run: Runner = powershell): Promise<SigningState> {
	const said = (await run(READ_SCRIPT, READ_TIMEOUT_MS))?.trim().split(/\r?\n/).pop()?.trim();
	return said === 'required' || said === 'not_required' ? said : 'unknown';
}

export async function changeSigning(on: boolean, run: Runner = powershell): Promise<SigningChange> {
	const answer = await run(elevateScript(on), ELEVATE_TIMEOUT_MS);
	const state = await signingState(run);
	if (answer === null || answer.includes('refused')) return { outcome: 'refused', state };
	return {
		outcome: state === (on ? 'required' : 'not_required') ? 'changed' : 'not_held',
		state
	};
}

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

export function registerSigning(reachOf: ReachCheck, hooks: SigningHooks): void {
	const { memory, run = powershell, confirm = askInWindow, driveKind, proof = askTheSift } = hooks;
	const windows = (hooks.platform ?? process.platform) === 'win32';
	let used: number | null = null;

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

export const scripts = {
	read: READ_SCRIPT,
	on: TURN_ON,
	off: TURN_OFF,
	elevate: elevateScript
};
