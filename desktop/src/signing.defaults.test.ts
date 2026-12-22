/* SMB signing with nothing injected: the real PowerShell call, the shell's own dialog, and the
 * question put to the window's own Sift. Only the process start and Electron are doubled. */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
	BrowserWindow,
	dialogAnswers,
	dialogCalls,
	dialogParents,
	fetchAnswers,
	fetched,
	ipcRenderer,
	reply,
	resetElectronStub,
	sender
} from '../test/electron-stub';

/* A fake Windows behind `execFile`: every start is recorded, and nothing is started. */
const pc = vi.hoisted(() => ({
	state: 'required',
	fails: false,
	/* The turn-off command as the approval line carries it, set once the module is loaded. */
	offLine: '',
	starts: [] as {
		file: string;
		args: string[];
		options: { timeout: number; windowsHide: boolean };
	}[]
}));

vi.mock('node:child_process', () => ({
	execFile: (
		file: string,
		args: string[],
		options: { timeout: number; windowsHide: boolean },
		done: (error: Error | null, stdout: string) => void
	) => {
		pc.starts.push({ file, args, options });
		const script = Buffer.from(args[args.length - 1] as string, 'base64').toString('utf16le');
		if (pc.fails) return done(new Error('no PowerShell'), '');
		if (script.includes('Get-SmbClientConfiguration')) return done(null, `${pc.state}\r\n`);
		pc.state = script.includes(pc.offLine) ? 'not_required' : 'required';
		done(null, 'exit 0\r\n');
	}
}));

const { GET_SIGNING, SET_SIGNING } = await import('./channels');
const { notePress, takeGesture } = await import('./gesture');
const { registerSigning, scripts, windowsPowerShell } = await import('./signing');
pc.offLine = Buffer.from(scripts.off, 'utf16le').toString('base64');
type SigningChange = import('./signing').SigningChange;
type SigningKept = import('./signing').SigningKept;
type SigningReport = import('./signing').SigningReport;

const HERE = 'http://127.0.0.1:5171';
const TURN_OFF_BUTTON = 1;

let kept: SigningKept;
let provedAt = 1;

function scriptOf(start: { args: string[] }): string {
	return Buffer.from(start.args[start.args.length - 1] as string, 'base64').toString('utf16le');
}

/* A password given again five seconds ago, by an admin, never used before. */
function freshPassword(): void {
	provedAt += 1;
	fetchAnswers.push(reply({ admin: true, proved_at: provedAt, seconds_ago: 5 }));
}

async function turnOff(): Promise<SigningChange> {
	notePress(sender.sender as object);
	return (await ipcRenderer.invoke(SET_SIGNING, false)) as SigningChange;
}

beforeEach(() => {
	resetElectronStub();
	pc.state = 'required';
	pc.fails = false;
	pc.starts.length = 0;
	kept = { signingOffFromSift: false, signingKeptOff: false };
	takeGesture(sender.sender as object);
	sender.senderFrame = { url: `${HERE}/settings/performance`, parent: null };
	registerSigning((url) => (url.startsWith('http://[') ? null : 'local'), {
		memory: { read: () => kept, keep: (changed) => (kept = { ...kept, ...changed }) },
		platform: 'win32',
		driveKind: async () => 'Fixed'
	});
});

describe('asking Windows', () => {
	it('starts Windows PowerShell hidden, with the script encoded and nothing else on the line', async () => {
		pc.state = 'not_required';
		const report = (await ipcRenderer.invoke(GET_SIGNING, [])) as SigningReport;
		expect(report.state).toBe('not_required');
		expect(pc.starts).toHaveLength(1);
		const [start] = pc.starts as [(typeof pc.starts)[number]];
		expect(start.file).toBe(windowsPowerShell());
		expect(start.args.slice(0, 3)).toEqual(['-NoProfile', '-NonInteractive', '-EncodedCommand']);
		expect(start.args).toHaveLength(4);
		expect(scriptOf(start)).toBe(scripts.read);
		expect(start.options.windowsHide).toBe(true);
		expect(start.options.timeout).toBeGreaterThan(0);
	});

	it('says unknown when PowerShell could not be started', async () => {
		pc.fails = true;
		const report = (await ipcRenderer.invoke(GET_SIGNING, [])) as SigningReport;
		expect(report.state).toBe('unknown');
	});
});

describe('the password, asked of the window-s own Sift', () => {
	it('is asked at the address the window is on', async () => {
		freshPassword();
		dialogAnswers.push(TURN_OFF_BUTTON);
		expect(await turnOff()).toEqual({ outcome: 'changed', state: 'not_required' });
		expect(fetched).toEqual([`${HERE}/api/auth/again`]);
		expect(kept.signingOffFromSift).toBe(true);
	});

	it.each([
		['a refusal', () => reply({}, { ok: false, status: 401 })],
		['an answer of another shape', () => reply({ admin: 'yes', proved_at: 1.5 })],
		['no answer', () => new Error('offline')]
	])('counts %s as no password, and changes nothing', async (_name, answer) => {
		fetchAnswers.push(answer());
		expect(await turnOff()).toEqual({ outcome: 'password', state: 'required' });
		expect(dialogCalls).toHaveLength(0);
		expect(pc.starts.map(scriptOf)).toEqual([scripts.read]);
	});

	it('is not asked at all where the window-s address cannot be read', async () => {
		sender.senderFrame = { url: 'not an address', parent: null };
		expect(await turnOff()).toEqual({ outcome: 'password', state: 'required' });
		expect(fetched).toHaveLength(0);
	});
});

describe('the dialog before turning it off', () => {
	it('stands over the window, and Cancel is the button Enter and Escape press', async () => {
		const window = new BrowserWindow({});
		freshPassword();
		expect(await turnOff()).toEqual({ outcome: 'canceled', state: 'required' });
		expect(dialogParents).toEqual([window]);
		expect(dialogCalls).toHaveLength(1);
		const [asked] = dialogCalls as [(typeof dialogCalls)[number]];
		expect(asked.buttons).toEqual(['Cancel', 'Turn signing off']);
		expect(asked.defaultId).toBe(0);
		expect(asked.cancelId).toBe(0);
		expect(pc.starts.map(scriptOf)).toEqual([scripts.read]);
	});

	it('still asks when the window has gone, and only its second button turns signing off', async () => {
		freshPassword();
		dialogAnswers.push(TURN_OFF_BUTTON);
		expect(await turnOff()).toEqual({ outcome: 'changed', state: 'not_required' });
		expect(dialogParents).toEqual([null]);
		expect(pc.starts.map(scriptOf)).toEqual([scripts.elevate(false), scripts.read]);
	});
});
