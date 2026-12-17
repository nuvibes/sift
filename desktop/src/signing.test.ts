/* SMB signing: read for this PC's own window, changed only through Windows' approval, said as it IS. */

import { beforeEach, describe, expect, it } from 'vitest';

import { ipcRenderer, resetElectronStub, sender } from '../test/electron-stub';
import { GET_SIGNING, KEEP_SIGNING_OFF, SET_SIGNING } from './channels';
import { notePress, takeGesture } from './gesture';
import type { Reach } from './origins';
import {
	PROVED_WITHIN_SECONDS,
	registerSigning,
	scripts,
	windowsPowerShell,
	type Proof,
	type Runner,
	type SigningChange,
	type SigningKept,
	type SigningReport
} from './signing';
import { REMOTE_VERBS } from './verbs';

const HERE = 'http://127.0.0.1:5171';
const AWAY = 'http://192.168.1.30:5171';
const reachOf = (url: string): Reach | null =>
	url.startsWith(HERE) ? 'local' : url.startsWith(AWAY) ? 'remote' : null;

/* A fake Windows: what the requirement is, and what the approval answers. Nothing is started. */
let windows: { state: string; approve: boolean; policy: string | null };
let ran: string[];
let asked: number;
let confirmAnswer: boolean;
let kept: SigningKept;
/* The Sift on this PC's answer about the window's session: a fresh password by default. */
let proof: Proof | null;
let proofAsked: string[];

const run: Runner = async (script) => {
	ran.push(script);
	if (script === scripts.read) return `${windows.state}\r\n`;
	if (!windows.approve) return 'refused';
	const on = script === scripts.elevate(true);
	if (!on && script !== scripts.elevate(false)) throw new Error('an unknown script');
	windows.state = windows.policy ?? (on ? 'required' : 'not_required');
	return 'exit 0';
};

function register(platform: NodeJS.Platform = 'win32'): void {
	registerSigning(reachOf, {
		memory: { read: () => kept, keep: (changed) => (kept = { ...kept, ...changed }) },
		proof: async (origin) => {
			proofAsked.push(origin);
			return proof;
		},
		run,
		confirm: async () => {
			asked += 1;
			return confirmAnswer;
		},
		platform,
		driveKind: async (letter) => (letter === 'Z' ? 'Network' : 'Fixed')
	});
}

beforeEach(() => {
	resetElectronStub();
	windows = { state: 'required', approve: true, policy: null };
	ran = [];
	asked = 0;
	confirmAnswer = true;
	kept = { signingOffFromSift: false, signingKeptOff: false };
	proof = { admin: true, proved_at: 1_000 + Math.floor(Math.random() * 1e6), seconds_ago: 5 };
	proofAsked = [];
	/* A press another test left is used up, so each test presses for itself. */
	takeGesture(sender.sender as object);
	sender.senderFrame = { url: `${HERE}/settings/performance`, parent: null };
	register();
});

async function read(folders: unknown = []): Promise<SigningReport | null> {
	return (await ipcRenderer.invoke(GET_SIGNING, folders)) as SigningReport | null;
}

async function keepOff(pressed = true): Promise<boolean> {
	if (pressed) notePress(sender.sender as object);
	return (await ipcRenderer.invoke(KEEP_SIGNING_OFF)) as boolean;
}

async function turn(on: unknown, pressed = true): Promise<SigningChange> {
	if (pressed) notePress(sender.sender as object);
	return (await ipcRenderer.invoke(SET_SIGNING, on)) as SigningChange;
}

describe('the command', () => {
	it('is one of two fixed commands, chosen by true or false alone', async () => {
		expect(scripts.on).toContain(
			'Set-SmbClientConfiguration -RequireSecuritySignature $true -Force'
		);
		expect(scripts.off).toContain(
			'Set-SmbClientConfiguration -RequireSecuritySignature $false -Force'
		);
		const elevated = scripts.elevate(false);
		expect(elevated).toContain('-Verb RunAs');
		expect(elevated).toContain(`-FilePath '${windowsPowerShell()}'`);
		expect(elevated).toContain(Buffer.from(scripts.off, 'utf16le').toString('base64'));
		expect(scripts.elevate(true)).toContain(Buffer.from(scripts.on, 'utf16le').toString('base64'));

		for (const sent of ['false', 0, null, { on: false }, 'Set-Anything']) {
			expect(await turn(sent)).toEqual({ outcome: 'unavailable', state: 'unknown' });
		}
		expect(ran).toEqual([]);
	});

	it('starts Windows PowerShell by its whole System32 path, whatever the variable says', () => {
		expect(windowsPowerShell('D:\\Windows')).toBe(
			'D:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe'
		);
		expect(windowsPowerShell("C:\\x';calc;'")).toBe(
			'C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe'
		);
	});
});

describe('who may ask', () => {
	it('is this PC-s own window, never a page from another computer or a frame inside one', async () => {
		expect(REMOTE_VERBS.has(GET_SIGNING) || REMOTE_VERBS.has(SET_SIGNING)).toBe(false);
		sender.senderFrame = { url: `${AWAY}/settings/performance`, parent: null };
		expect(await read(['\\\\nas\\photos'])).toBeNull();
		expect((await turn(false)).outcome).toBe('unavailable');
		sender.senderFrame = { url: `${HERE}/x`, parent: {} };
		expect(await read()).toBeNull();
		expect((await turn(true)).outcome).toBe('unavailable');
		expect(ran).toEqual([]);
	});

	it('needs a press first', async () => {
		expect((await turn(true, false)).outcome).toBe('unavailable');
		expect(ran).toEqual([]);
	});

	it('is Windows only', async () => {
		resetElectronStub();
		register('linux');
		expect(await read(['\\\\nas\\photos'])).toBeNull();
		expect((await turn(false)).outcome).toBe('unavailable');
		expect(ran).toEqual([]);
	});
});

describe('what it reads', () => {
	it('says whether a library folder is on a share, a letter that points at one included', async () => {
		expect((await read(['C:\\Photos', 'D:\\More']))?.shares).toBe(false);
		expect((await read(['C:\\Photos', 'Z:\\Photos']))?.shares).toBe(true);
		expect((await read(['\\\\nas\\photos']))?.shares).toBe(true);
		expect((await read('\\\\nas\\photos'))?.shares).toBe(false);
	});

	it('reads the live state each time', async () => {
		expect((await read())?.state).toBe('required');
		windows.state = 'not_required';
		expect((await read())?.state).toBe('not_required');
		windows.state = 'garbled';
		expect((await read())?.state).toBe('unknown');
	});
});

describe('turning it off and on', () => {
	it('asks in the shell-s own dialog before turning it off, and a No changes nothing', async () => {
		confirmAnswer = false;
		expect(await turn(false)).toEqual({ outcome: 'canceled', state: 'required' });
		expect(asked).toBe(1);
		expect(ran).toEqual([scripts.read]);
	});

	it('turns it on with no dialog', async () => {
		windows.state = 'not_required';
		expect(await turn(true)).toEqual({ outcome: 'changed', state: 'required' });
		expect(asked).toBe(0);
	});

	it('says a refused approval as nothing changed, with the state read back', async () => {
		windows.approve = false;
		expect(await turn(false)).toEqual({ outcome: 'refused', state: 'required' });
		expect(kept.signingOffFromSift).toBe(false);
	});

	it('says what it IS when that differs from the ask, as a managed PC puts it back', async () => {
		windows.policy = 'required';
		expect(await turn(false)).toEqual({ outcome: 'not_held', state: 'required' });
		expect(kept.signingOffFromSift).toBe(false);
	});
});

describe('the reminder', () => {
	it('is owed only after Sift turned it off, and clears once it reads as required', async () => {
		windows.state = 'not_required';
		expect((await read())?.offFromSift).toBe(false);

		windows.state = 'required';
		expect((await turn(false)).outcome).toBe('changed');
		expect((await read())?.offFromSift).toBe(true);

		/* Turned back on anywhere else: the next read clears it. */
		windows.state = 'required';
		expect((await read())?.offFromSift).toBe(false);
		windows.state = 'not_required';
		expect((await read())?.offFromSift).toBe(false);
	});
});

describe('the password, given again just before turning it off', () => {
	it('is checked here, with the window-s own Sift, and a change without it is refused', async () => {
		proof = { admin: true, proved_at: 0, seconds_ago: 1_800_000_000 };
		expect(await turn(false)).toEqual({ outcome: 'password', state: 'required' });
		expect(proofAsked).toEqual([HERE]);
		expect(asked).toBe(0);
		expect(ran).toEqual([scripts.read]);

		proof = null;
		expect((await turn(false)).outcome).toBe('password');
	});

	it('refuses a stale one, one already used, and one given by somebody who is not an admin', async () => {
		proof = { admin: true, proved_at: 7, seconds_ago: PROVED_WITHIN_SECONDS };
		expect((await turn(false)).outcome).toBe('password');

		proof = { admin: false, proved_at: 8, seconds_ago: 3 };
		expect((await turn(false)).outcome).toBe('password');

		proof = { admin: true, proved_at: 9, seconds_ago: 3 };
		expect((await turn(false)).outcome).toBe('changed');
		windows.state = 'required';
		expect((await turn(false)).outcome).toBe('password');
		expect(asked).toBe(1);
	});

	it('is never asked to turn it back on', async () => {
		windows.state = 'not_required';
		proof = null;
		expect((await turn(true)).outcome).toBe('changed');
		expect(proofAsked).toEqual([]);
	});
});

describe('Keep it off', () => {
	it('silences the reminder until signing is turned on and off from Sift again', async () => {
		expect(await keepOff()).toBe(false);
		expect(kept.signingKeptOff).toBe(false);

		expect((await turn(false)).outcome).toBe('changed');
		expect(await keepOff(false)).toBe(false);
		expect(await keepOff()).toBe(true);
		expect(await read()).toMatchObject({ offFromSift: true, keptOff: true });

		/* On again from anywhere: both are cleared on the next read. */
		windows.state = 'required';
		expect(await read()).toMatchObject({ offFromSift: false, keptOff: false });
		expect(kept).toEqual({ signingOffFromSift: false, signingKeptOff: false });

		proof = { ...(proof as Proof), proved_at: 99 };
		expect((await turn(false)).outcome).toBe('changed');
		expect(await read()).toMatchObject({ offFromSift: true, keptOff: false });
	});

	it('is undone by turning it off from Sift again, with no read between', async () => {
		kept = { signingOffFromSift: true, signingKeptOff: true };
		windows.state = 'required';
		expect((await turn(false)).outcome).toBe('changed');
		expect(kept).toEqual({ signingOffFromSift: true, signingKeptOff: false });
	});

	it('is this PC-s own window only', async () => {
		kept = { signingOffFromSift: true, signingKeptOff: false };
		windows.state = 'not_required';
		sender.senderFrame = { url: `${AWAY}/settings/performance`, parent: null };
		expect(await keepOff()).toBe(false);
		expect(kept.signingKeptOff).toBe(false);
	});
});
