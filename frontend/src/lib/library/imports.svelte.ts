import { leftOf } from '$lib/jobs/left';
import { api, ApiError } from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import type { components } from '$lib/api/schema';
import type { JobsPage } from '$lib/jobs/family';
import { OneRead } from '$lib/jobs/one-read';
import { untrack } from 'svelte';

import { TAKEN_EVERY_MS, WalkingPace } from '$lib/library/changes.svelte';

/* LIVE: followed by routes/+layout.svelte (heardJobs and heardDownloads on the jobs, downloads and settings bells) */

const IN_FLIGHT = new Set(['queued', 'running']);

export type Glance = components['schemas']['DownloadsAtAGlance'];

export const NOTHING_TO_GLANCE_AT: Glance = {
	downloading: 0,
	waiting_for_cookies: 0,
	sites_waiting: [],
	landed_unseen: 0,
	failed_unseen: 0
};

type JobRow = Pick<
	components['schemas']['JobView'],
	'id' | 'parent_id' | 'type' | 'state' | 'run_after'
>;

type Importing = components['schemas']['Importing'];

export type QueueGlance = components['schemas']['QueueGlance'];

const REMEMBERED = 500;

const NOT_AN_ADMIN = "You aren't signed in as an admin.";

export const SETTLE_MS = 6000;

export class Imports {
	queue = $state<QueueGlance | null>(null);

	busy = $state(0);

	arriving = $state(0);

	arrivingFile = $state<{ id: string; name: string } | null>(null);

	tasks = $state<JobsPage | null>(null);

	#sent = 0;
	#tasksFrom = 0;
	#importingFrom = 0;
	#glanceFrom = 0;

	sent(): number {
		this.#sent += 1;
		return this.#sent;
	}

	hold(page: JobsPage, sent: number): void {
		if (sent < this.#tasksFrom) return;
		this.#tasksFrom = sent;
		this.tasks = page;
		this.#import(page.importing, sent);
	}

	#import(importing: Importing, sent: number): void {
		if (sent < this.#importingFrom) return;
		this.#importingFrom = sent;
		this.arriving = importing.files;
		const { asset_id: id, name } = importing;
		this.arrivingFile = id && name ? { id, name } : null;
	}

	downloading = $state(0);

	working = $state(0);

	downloadFailed = $state(false);
	downloadSucceeded = $state(false);

	waitingForCookies = $state(0);

	sitesWaiting = $state<components['schemas']['SiteWaitingForCookies'][]>([]);

	expiredCookies = $state(0);

	passwordWanted = $state(0);

	get cookiesWanted(): number {
		return this.waitingForCookies + this.expiredCookies;
	}

	async readCookies(): Promise<void> {
		if (this.#refused) return;
		try {
			const saved = await api.get<components['schemas']['ConnectionItem'][]>('/site-connections');
			this.expiredCookies = saved.filter((one) => one.state === 'expired').length;
		} catch {}
	}

	get downloadStatus(): 'error' | 'success' | 'none' {
		if (this.downloadFailed) return 'error';
		if (this.downloadSucceeded) return 'success';
		return 'none';
	}

	clearDownloadStatus(): void {
		this.downloadFailed = false;
		this.downloadSucceeded = false;
		void api.post('/downloads/seen', {}).catch(() => {});
	}

	async readDownloads(): Promise<void> {
		if (this.#refused) return;
		const turn = this.#turn;
		try {
			const waiting = untrack(() => this.waitingForCookies);
			const facts = await api.get<Glance>('/downloads/glance');
			if (turn !== this.#turn) return;
			this.glance(facts);
			if (!this.#askedAboutCookies || this.waitingForCookies !== waiting) {
				this.#askedAboutCookies = true;
				void this.readCookies();
			}
		} catch {}
	}

	glance(facts: Glance): void {
		this.downloading = facts.downloading;
		this.waitingForCookies = facts.waiting_for_cookies;
		this.sitesWaiting = facts.sites_waiting ?? [];
		this.downloadFailed = facts.failed_unseen > 0;
		this.downloadSucceeded = facts.landed_unseen > 0;
	}

	settled = $state(0);

	pulse = $state(0);

	page = $state<JobsPage | null>(null);

	problem = $state<string | null>(null);

	live = $state(false);

	#refused = false;

	#active = new Set<string>();
	#seen = new Set<string>();
	#askedAboutCookies = false;

	#settling: ReturnType<typeof setTimeout> | null = null;

	forgetRefusal(): void {
		this.#refused = false;
	}

	#turn = 0;

	#queuePace: WalkingPace | null = null;
	#glancePace: WalkingPace | null = null;
	#lookPace: WalkingPace | null = null;

	#told = false;

	#followed: QueueGlance['followed'] | null = null;
	#follows = new Map<string, () => void>([['download', () => this.heardDownloads()]]);

	#drawing = 0;
	#drawn: Promise<void> = Promise.resolve();

	told(said: QueueGlance): void {
		this.#told = true;
		this.#take(said, this.sent());
	}

	heardJobs(): void {
		if (!this.#told) {
			this.#lookPace ??= new WalkingPace(() => this.look(), TAKEN_EVERY_MS);
			this.#lookPace.bell();
		}
		this.#told = false;
		this.#tasksPace().bell();
	}

	#tasksPace(): WalkingPace {
		this.#queuePace ??= new WalkingPace(() =>
			this.#drawing > 0 ? (this.#drawn = this.refresh()) : undefined
		);
		return this.#queuePace;
	}

	async look(): Promise<void> {
		if (this.#refused) return;
		const turn = this.#turn;
		const sent = this.sent();
		try {
			const said = await api.get<QueueGlance>('/jobs/glance');
			if (turn === this.#turn) this.#take(said, sent);
		} catch (error) {
			if (turn === this.#turn) this.#refusedBy(error);
		}
	}

	drawsTasks(): { read: Promise<void>; done: () => void } {
		this.#drawing += 1;
		if (this.#drawing === 1) untrack(() => this.#tasksPace().now());
		let over = false;
		return {
			read: this.#drawn,
			done: () => {
				if (!over) this.#drawing -= 1;
				over = true;
			}
		};
	}

	#take(said: QueueGlance, sent: number): void {
		if (sent < this.#glanceFrom) return;
		this.#glanceFrom = sent;
		this.#import(said.importing, sent);
		untrack(() => this.glanceAtQueue(said));
	}

	glanceAtQueue(said: QueueGlance): void {
		const landed = said.arriving < this.busy || said.scanning < (this.queue?.scanning ?? 0);
		this.queue = said;
		this.busy = said.arriving;
		this.working = said.working;
		this.passwordWanted = said.password_wanted;
		this.pulse += 1;
		if (landed) this.settled += 1;
		const before = this.#followed;
		this.#followed = said.followed ?? {};
		if (before === null) return;
		for (const [kind, ask] of this.#follows)
			if (JSON.stringify(before[kind]) !== JSON.stringify(this.#followed[kind])) ask();
	}

	whenTasksMove(kind: 'performance_benchmark', ask: () => void): void {
		this.#follows.set(kind, ask);
	}

	heardDownloads(): void {
		this.#glancePace ??= new WalkingPace(() => this.readDownloads());
		this.#glancePace.bell();
	}

	stop(): void {
		this.#queuePace?.stop();
		this.#glancePace?.stop();
		this.#lookPace?.stop();
		this.#queuePace = null;
		this.#glancePace = null;
		this.#lookPace = null;
		this.#told = false;
		this.#followed = null;
		this.#turn += 1;
		this.#reads.forget();
		this.#settleOwed = false;
		if (this.#settling !== null) clearTimeout(this.#settling);
		this.#settling = null;
		this.live = false;
		this.#quiet();
	}

	#reads = new OneRead(() => this.#readOnce());

	#settleOwed = false;

	refresh(settle = true): Promise<void> {
		if (settle) this.#settleOwed = true;
		return this.#reads.ask();
	}

	async #readOnce(): Promise<void> {
		if (this.#refused) return;
		const turn = this.#turn;
		const settle = this.#settleOwed;
		this.#settleOwed = false;
		try {
			const sent = this.sent();
			const page = await api.get<JobsPage>('/jobs');
			if (turn !== this.#turn) return;
			this.page = page;
			this.problem = null;
			this.live = true;
			this.hold(page, sent);
			this.apply(page);
			if (settle) this.#settleLater(page);
		} catch (error) {
			if (turn !== this.#turn) return;
			this.live = false;
			if (this.#refusedBy(error)) return;
			this.problem = error instanceof ApiError ? error.message : UNREACHABLE;
		}
	}

	#refusedBy(error: unknown): boolean {
		if (!(error instanceof ApiError) || (error.status !== 401 && error.status !== 403))
			return false;
		this.problem = NOT_AN_ADMIN;
		this.#refused = true;
		this.#quiet();
		return true;
	}

	#settleLater(page: JobsPage): void {
		if (this.#settling !== null) {
			clearTimeout(this.#settling);
			this.#settling = null;
		}
		const families = Object.values(page.families ?? {});
		if (families.some(({ record }) => record.state === 'working' || record.state === 'due')) return;
		const unsettled = families.some(({ record }) => record.state === 'idle' && leftOf(record) > 0);
		if (!unsettled) return;
		this.#settling = setTimeout(() => {
			this.#settling = null;
			void this.refresh(false);
		}, SETTLE_MS);
	}

	#quiet(): void {
		this.queue = null;
		this.busy = 0;
		this.arriving = 0;
		this.arrivingFile = null;
		this.downloading = 0;
		this.working = 0;
		this.waitingForCookies = 0;
		this.expiredCookies = 0;
		this.passwordWanted = 0;
		this.page = null;
		this.tasks = null;
	}

	apply(page: { jobs: JobRow[] }): void {
		this.#active = new Set();
		if (this.#seen.size > REMEMBERED) this.#seen = new Set();

		for (const job of page.jobs) {
			this.#seen.add(job.id);
			if (IN_FLIGHT.has(job.state)) this.#active.add(job.id);
		}
		this.pulse += 1;
	}

	landed(jobId: string): boolean {
		return this.#seen.has(jobId) && !this.#active.has(jobId);
	}
}

export const imports = new Imports();
