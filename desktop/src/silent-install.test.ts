/* An update asked from another computer: the same verified chain, and an installer with no window. */

import { createHash, generateKeyPairSync, sign as signWith } from 'node:crypto';
import { EventEmitter } from 'node:events';
import * as fs from 'node:fs';
import * as os from 'node:os';
import * as nodePath from 'node:path';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fetchAnswers, openedPaths, paths, reply, resetElectronStub } from '../test/electron-stub';

const started = vi.hoisted(() => ({ paths: [] as string[], answer: '' }));
vi.mock('./silent-install', async (original) => ({
	...(await original<typeof import('./silent-install')>()),
	startSilently: async (installer: string) => {
		started.paths.push(installer);
		return started.answer;
	}
}));

import { applyUpdate } from './update';

/* --- the launcher itself ---------------------------------------------------------------------- */

describe('startSilently', () => {
	class FakeChild extends EventEmitter {
		unrefs = 0;
		unref(): void {
			this.unrefs += 1;
		}
	}

	async function real() {
		return (await vi.importActual<typeof import('./silent-install')>('./silent-install'))
			.startSilently;
	}

	it('starts the installer on its own with the silent switches, and lets it outlive the shell', async () => {
		const { SILENT_INSTALL_ARGS } =
			await vi.importActual<typeof import('./silent-install')>('./silent-install');
		const child = new FakeChild();
		const calls: unknown[][] = [];
		const spawnDouble = ((...args: unknown[]) => {
			calls.push(args);
			queueMicrotask(() => child.emit('spawn'));
			return child;
		}) as unknown as typeof import('node:child_process').spawn;

		expect(await (await real())('C:/staging/setup.exe', spawnDouble)).toBe('');
		expect(calls).toEqual([
			[
				'C:/staging/setup.exe',
				['--updated', '/S', '--force-run'],
				{ detached: true, stdio: 'ignore', windowsHide: true }
			]
		]);
		expect(SILENT_INSTALL_ARGS).toContain('/S');
		expect(child.unrefs).toBe(1);
	});

	it('says why when the installer will not start', async () => {
		const child = new FakeChild();
		const spawnDouble = (() => {
			queueMicrotask(() => child.emit('error', new Error('ENOENT')));
			return child;
		}) as unknown as typeof import('node:child_process').spawn;
		expect(await (await real())('C:/staging/setup.exe', spawnDouble)).toBe('ENOENT');

		const silent = new FakeChild();
		const unnamed = (() => {
			queueMicrotask(() => silent.emit('error', new Error('')));
			return silent;
		}) as unknown as typeof import('node:child_process').spawn;
		expect(await (await real())('C:/staging/setup.exe', unnamed)).not.toBe('');
	});

	it('says why when starting it throws', async () => {
		const throws = (() => {
			throw new Error('EACCES');
		}) as unknown as typeof import('node:child_process').spawn;
		const thrownString = (() => {
			throw 'refused';
		}) as unknown as typeof import('node:child_process').spawn;
		expect(await (await real())('C:/staging/setup.exe', throws)).toBe('EACCES');
		expect(await (await real())('C:/staging/setup.exe', thrownString)).toBe('refused');
	});
});

/* --- the chain, launched silently ------------------------------------------------------------- */

function aKeyPair() {
	const { publicKey, privateKey } = generateKeyPairSync('ed25519');
	const raw = publicKey.export({ format: 'der', type: 'spki' }).subarray(12);
	const keyId = Buffer.from('0123456789abcdef', 'hex');
	return {
		privateKey,
		keyId,
		published: Buffer.concat([Buffer.from('Ed'), keyId, raw]).toString('base64')
	};
}

function signatureFile(content: Buffer, pair: ReturnType<typeof aKeyPair>): string {
	const header = Buffer.concat([Buffer.from('Ed'), pair.keyId]);
	const raw = Buffer.concat([header, signWith(null, content, pair.privateKey)]);
	return `untrusted comment: signature\n${raw.toString('base64')}\ntrusted comment: x\n`;
}

const INSTALLER = Buffer.from('this stands in for an installer');
const NAME = 'Sift-0.2.1-x64-setup.exe';

function queue(pair: ReturnType<typeof aKeyPair>, version = '0.2.1'): void {
	const described = Buffer.from(
		JSON.stringify({
			version,
			installer: NAME,
			sha256: createHash('sha256').update(INSTALLER).digest('hex')
		})
	);
	fetchAnswers.push(
		reply({
			tag_name: `v${version}`,
			assets: [
				{ name: NAME, browser_download_url: 'https://x/setup.exe' },
				{ name: `${NAME}.manifest.json`, browser_download_url: 'https://x/manifest' },
				{ name: `${NAME}.manifest.json.minisig`, browser_download_url: 'https://x/minisig' }
			]
		})
	);
	fetchAnswers.push(reply(described.toString('utf8')));
	fetchAnswers.push(reply(signatureFile(described, pair)));
	fetchAnswers.push(reply(INSTALLER.toString('utf8')));
}

let temp: string;

beforeEach(() => {
	resetElectronStub();
	started.paths.length = 0;
	started.answer = '';
	temp = fs.mkdtempSync(nodePath.join(os.tmpdir(), 'sift-silent-'));
	paths.temp = temp;
});

afterEach(() => {
	fs.rmSync(temp, { recursive: true, force: true });
});

describe('applyUpdate, silent', () => {
	it('runs the verified installer with no window, and never opens one', async () => {
		const pair = aKeyPair();
		queue(pair);
		let left = 0;

		const outcome = await applyUpdate('https://feed', pair.published, {
			running: '0.2.0',
			silent: true,
			afterLaunch: () => {
				left += 1;
			}
		});

		expect(outcome).toEqual({ ok: true, version: '0.2.1' });
		expect(openedPaths).toEqual([]);
		expect(started.paths).toHaveLength(1);
		expect(fs.readFileSync(started.paths[0] as string, 'utf8')).toBe(INSTALLER.toString('utf8'));
		expect(left).toBe(1);
	});

	it('stays, and says failed, when the silent installer does not start', async () => {
		const pair = aKeyPair();
		queue(pair);
		started.answer = 'ENOENT';
		let left = 0;

		const outcome = await applyUpdate('https://feed', pair.published, {
			running: '0.2.0',
			silent: true,
			afterLaunch: () => {
				left += 1;
			}
		});

		expect(outcome).toEqual({ ok: false, reason: 'failed' });
		expect(left).toBe(0);
	});

	it('installs nothing that is not strictly newer than this copy, silently or not', async () => {
		for (const running of ['0.2.1', '0.2.2', 'not-a-version']) {
			/* A refused release leaves its installer unread, so each round starts on an empty queue. */
			fetchAnswers.length = 0;
			const pair = aKeyPair();
			queue(pair);
			expect(await applyUpdate('https://feed', pair.published, { running, silent: true })).toEqual({
				ok: false,
				reason: 'none'
			});
		}
		expect(started.paths).toEqual([]);
	});

	it('runs nothing for a release signed by another key', async () => {
		queue(aKeyPair());
		const outcome = await applyUpdate('https://feed', aKeyPair().published, {
			running: '0.2.0',
			silent: true
		});
		expect(outcome).toEqual({ ok: false, reason: 'unverified' });
		expect(started.paths).toEqual([]);
	});

	it('opens the installer on the screen when it is not asked to be silent', async () => {
		const pair = aKeyPair();
		queue(pair);
		const outcome = await applyUpdate('https://feed', pair.published, {
			running: '0.2.0',
			afterLaunch: () => {}
		});
		expect(outcome).toEqual({ ok: true, version: '0.2.1' });
		expect(started.paths).toEqual([]);
		expect(openedPaths).toHaveLength(1);
	});
});
