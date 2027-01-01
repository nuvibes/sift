import { spawn, type ChildProcess } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';

import { openStart } from './backendlog';
import { writeFacts } from './facts';
import { log as shellLog } from './log';
import { backendLogFile, bundlePaths } from './paths';
import type { DataLocations } from './paths';

export const PORT = 5171;
export const HOST = '127.0.0.1';
export const ORIGIN = `http://${HOST}:${PORT}`;

export const SHARED_HOST = '0.0.0.0';

const HEALTH_TIMEOUT_MS = 90_000;
const MOST_START_MS = 30 * 60_000;
const HEALTH_INTERVAL_MS = 250;

export const READY_LINE = 'sift.listening';
const READY = /(?:^|\n)sift\.listening\r?\n/;

export const STARTING_LINE = 'sift.starting';
const STARTING = /(?:^|\n)sift\.starting\r?\n/;

export const CHECKING_LINE = 'sift.checking';

const CHECKING = /^sift\.checking(?: (\d+) (\d+)(?: (\d+))?)?$/;

export interface LibraryCheck {
	read?: number | undefined;
	whole?: number | undefined;
	secondsLeft?: number | undefined;
}

export function beatReader(told: (check: LibraryCheck | null) => void): (text: string) => void {
	let rest = '';
	let checked = false;
	return (text) => {
		const lines = (rest + text).split(/\r?\n/);
		rest = (lines.pop() ?? '').slice(-256);
		for (const line of lines) {
			const check = CHECKING.exec(line);
			if (check !== null) {
				checked = true;
				const [read, whole, secondsLeft] = check
					.slice(1)
					.map((one) => (one ? Number(one) : undefined));
				told({ read, whole, secondsLeft });
			} else if (line === STARTING_LINE) {
				if (!checked) told(null);
				checked = false;
			}
		}
	};
}

const STOP_TIMEOUT_MS = 40_000;

const MAX_RESTARTS = 3;
const RESTART_WINDOW_MS = 5 * 60_000;

export const DRAIN_MS = 2_000;

export function exitCodeWords(code: number | null): string {
	if (code === null) return 'Sift closed without an exit code.';
	const unsigned = code >>> 0;
	const hex = unsigned >= 0x80000000 ? ` (0x${unsigned.toString(16).toUpperCase()})` : '';
	return `Sift closed with exit code ${unsigned}${hex}.`;
}

export const ASKED_TO_RESTART = 86;

export const INTERPRETER_ARGS = ['-I', '-u'] as const;

export class BackendStartError extends Error {
	constructor(
		message: string,
		readonly detail: string,
		readonly crashed = false,
		readonly code: number | null = null
	) {
		super(message);
		this.name = 'BackendStartError';
	}
}

export async function assertPortIsFree(port: number): Promise<void> {
	const net = await import('node:net');

	const probe = (address: string): Promise<boolean> =>
		new Promise((resolve) => {
			const server = net.createServer();
			server.once('error', () => resolve(false));
			server.once('listening', () => server.close(() => resolve(true)));
			server.listen(port, address);
		});

	if (!(await probe(HOST))) {
		throw new BackendStartError(
			`Another app is already using port ${port} on this device.`,
			'Sift may already be running. Look for it on the taskbar and in the notification area, or close the other app, then start Sift again.'
		);
	}

	if (!(await probe('0.0.0.0'))) {
		throw new BackendStartError(
			`Another app is already using port ${port} on this device.`,
			"This is usually another copy of Sift that's sharing its library on your network. " +
				'Close the other copy, then start Sift again. Otherwise you may open the wrong library.'
		);
	}
}

export class Backend {
	private child: ChildProcess | null = null;
	private restarts: number[] = [];
	private stopping = false;
	private lastExit: number | null = null;
	private startNumber: number | null = null;
	private drained: Promise<void> = Promise.resolve();
	private listening = false;
	private alive = 0;
	private heard: (() => void) | null = null;

	constructor(
		private readonly locations: DataLocations,
		private readonly onGaveUp: (reason: string, crashed: boolean, code?: number | null) => void,
		private shareOnNetwork = false,
		private readonly takesOverRestart: () => boolean = () => false,
		private readonly releaseFeed: string | null = null,
		private readonly shellLink: { url: string; token: string } | null = null,
		private readonly holdOptional = false,
		private readonly onBeat: (check: LibraryCheck | null) => void = () => {}
	) {}

	async start(): Promise<void> {
		await assertPortIsFree(PORT);
		this.spawnChild();
		await this.waitForHealth();
	}

	async listenOnNetwork(share: boolean): Promise<boolean> {
		if (share === this.shareOnNetwork) return true;
		const previous = this.shareOnNetwork;
		if (await this.relisten(share)) return true;
		if (await this.relisten(previous)) return false;
		this.onGaveUp(
			"Sift changed your network sharing setting, but couldn't restart. " +
				`See the end of ${backendLogFile()} for the reason.`,
			false
		);
		return false;
	}

	private async relisten(share: boolean): Promise<boolean> {
		await this.stop();
		this.shareOnNetwork = share;
		this.stopping = false;
		try {
			await this.start();
			return true;
		} catch {
			await this.stop();
			return false;
		}
	}

	private spawnChild(): void {
		const { python, vendorBin } = bundlePaths();
		if (!fs.existsSync(python)) {
			throw new BackendStartError(
				"Sift can't find Python, which it needs to run.",
				`Sift looked for Python in ${python}. Install Sift again to fix this. In a ` +
					'development checkout, create the environment first.'
			);
		}

		const log = openStart();
		this.startNumber = log.start;

		const childEnv: NodeJS.ProcessEnv = {
			...process.env,
			SIFT_DATA_DIR: this.locations.dataDir,
			SIFT_CACHE_DIR: this.locations.cacheDir,
			SIFT_HOST: this.shareOnNetwork ? SHARED_HOST : HOST,
			SIFT_PORT: String(PORT),
			SIFT_FFMPEG_PATH: path.join(vendorBin, 'ffmpeg.exe'),
			SIFT_FFPROBE_PATH: path.join(vendorBin, 'ffprobe.exe'),
			SIFT_WEBPINFO_PATH: path.join(vendorBin, 'webpinfo.exe'),
			SIFT_ANIM_DUMP_PATH: path.join(vendorBin, 'anim_dump.exe'),
			// quirk: Python's -I flag makes it ignore every PYTHON* variable, PYTHONUNBUFFERED among them
			SIFT_STOP_ON_STDIN_EOF: 'true',
			SIFT_APP_LOG_DIR: path.dirname(backendLogFile()),
			...(this.holdOptional ? { SIFT_HOLD_OPTIONAL_FEATURES: 'true' } : {}),
			...(this.releaseFeed === null ? {} : { SIFT_RELEASE_FEED_URL: this.releaseFeed }),
			...(this.shellLink === null
				? {}
				: { SIFT_SHELL_URL: this.shellLink.url, SIFT_SHELL_TOKEN: this.shellLink.token })
		};

		this.child = spawn(python, [...INTERPRETER_ARGS, '-m', 'sift.main'], {
			env: childEnv,
			stdio: ['pipe', 'pipe', 'pipe'],
			windowsHide: true
		});
		shellLog.info('backend.spawned', { uptime_ms: Math.round(process.uptime() * 1000) });
		void writeFacts(python, this.holdOptional);
		this.listening = false;
		this.alive = Date.now();
		let tail = '\n';
		const beats = beatReader(this.onBeat);
		this.child.stdout?.on('data', (chunk: Buffer) => {
			log.write(chunk);
			if (this.listening) return;
			beats(chunk.toString('utf8'));
			tail = (tail + chunk.toString('utf8')).slice(-256);
			if (!READY.test(tail)) {
				if (!STARTING.test(tail)) return;
				this.alive = Date.now();
				tail = '';
				return;
			}
			this.listening = true;
			this.heard?.();
		});
		this.child.stderr?.on('data', (chunk: Buffer) => log.write(chunk));
		const closed = new Promise<void>((done) => this.child?.once('close', () => done()));
		void closed.then(() => log.close());

		this.child.once('exit', (code) => {
			this.lastExit = code;
			this.drained = Promise.race([closed, new Promise<void>((r) => setTimeout(r, DRAIN_MS))]);
			this.child = null;
			if (this.stopping) {
				shellLog.info('backend.stopped', { code });
				return;
			}
			if (code === ASKED_TO_RESTART) {
				shellLog.info('backend.restart_asked', {});
				if (this.takesOverRestart()) return;
				this.startAgain('asked');
				return;
			}
			shellLog.warning('backend.exited', { code });
			this.handleUnexpectedExit();
		});
	}

	private startAgain(why: 'asked' | 'stopped'): void {
		try {
			this.spawnChild();
			shellLog.info('backend.started_again', { why });
		} catch (err) {
			const reason = err instanceof Error ? err.message : String(err);
			shellLog.error('backend.gave_up', { reason });
			this.onGaveUp(reason, false);
		}
	}

	private handleUnexpectedExit(): void {
		const now = Date.now();
		this.restarts = this.restarts.filter((t) => now - t < RESTART_WINDOW_MS);
		if (this.restarts.length >= MAX_RESTARTS) {
			shellLog.error('backend.gave_up', {
				restarts: this.restarts.length + 1,
				code: this.lastExit
			});
			void this.drained.then(() =>
				this.onGaveUp(
					`Sift crashed ${MAX_RESTARTS + 1} times in a few minutes, so it won't restart automatically. ${this.lastWords()}`,
					true,
					this.lastExit
				)
			);
			return;
		}
		this.restarts.push(now);
		this.startAgain('stopped');
	}

	private async waitForHealth(): Promise<void> {
		const began = Date.now();
		let lastError = '';
		while (
			Date.now() - Math.max(began, this.alive) < HEALTH_TIMEOUT_MS &&
			Date.now() - began < MOST_START_MS
		) {
			if (this.child === null) {
				await this.drained;
				throw new BackendStartError(
					'Sift crashed while it was starting.',
					this.lastWords(),
					true,
					this.lastExit
				);
			}
			if (this.listening) return;
			try {
				const res = await fetch(`${ORIGIN}/health`, { signal: AbortSignal.timeout(2_000) });
				if (res.ok) return;
				lastError = `/health answered ${res.status}`;
			} catch (err) {
				lastError = err instanceof Error ? err.message : String(err);
			}
			await this.untilHeardOr(HEALTH_INTERVAL_MS);
		}
		throw new BackendStartError(
			"Sift started but didn't finish loading.",
			`${lastError}\n\n${this.tailOfLog()}`
		);
	}

	private untilHeardOr(ms: number): Promise<void> {
		return new Promise<void>((done) => {
			const timer = setTimeout(finish, ms);
			function finish(): void {
				clearTimeout(timer);
				done();
			}
			this.heard = finish;
		}).finally(() => {
			this.heard = null;
		});
	}

	private lastWords(): string {
		const which =
			this.startNumber === null ? '' : `The last lines Sift wrote in start ${this.startNumber}:\n`;
		return `${exitCodeWords(this.lastExit)}\n\n${which}${this.tailOfLog()}`;
	}

	private tailOfLog(): string {
		try {
			const text = fs.readFileSync(backendLogFile(), 'utf8');
			return text.split('\n').slice(-25).join('\n').trim();
		} catch {
			return `(Sift wrote nothing in ${backendLogFile()})`;
		}
	}

	async stop(): Promise<void> {
		this.stopping = true;
		const child = this.child;
		if (child === null) return;
		try {
			child.stdin?.end();
		} catch {}
		await new Promise<void>((resolve) => {
			const timer = setTimeout(() => {
				child.kill();
				resolve();
			}, STOP_TIMEOUT_MS);
			child.once('exit', () => {
				clearTimeout(timer);
				resolve();
			});
		});
	}
}
