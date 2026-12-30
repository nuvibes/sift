/* The work queue's first page, read once for everybody who needs it, and reduced to what a
 * screen asks. */

import { leftOf } from '$lib/jobs/left';
import { api, ApiError } from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import type { components } from '$lib/api/schema';
import type { JobsPage } from '$lib/jobs/family';
import { OneRead } from '$lib/jobs/one-read';
import { untrack } from 'svelte';

import { TAKEN_EVERY_MS, WalkingPace } from '$lib/library/changes.svelte';

/* LIVE: followed by routes/+layout.svelte (heardJobs and heardDownloads on the jobs, downloads and settings bells) */

/* The work that means "a file is on its way into the library". */
const ARRIVING = new Set(['import', 'download', 'probe', 'thumbnail', 'preview', 'sprite']);

const IN_FLIGHT = new Set(['queued', 'running']);

/** What the Downloads row on the rail says, as the server reads it off the download rows. */
export type Glance = components['schemas']['DownloadsAtAGlance'];

/** Nothing fetching, nothing waiting, nothing unseen: a window before its first read. */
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

/* What the counters below actually read. `working` is the whole queue's, downloads left out. */
type Counted = Pick<JobsPage, 'working'> & { jobs: JobRow[] };

type Importing = components['schemas']['Importing'];

/* How many job ids to remember having seen before starting again. */
const REMEMBERED = 500;

const NOT_AN_ADMIN = "You aren't signed in as an admin.";

/** How long after the queue's last word the screen reads once more. */
export const SETTLE_MS = 6000;

export class Imports {
	/** How many pieces of work are in flight that will end in something new to look at. */
	busy = $state(0);

	/** How many FILES are being imported: what "Importing N files" says. */
	arriving = $state(0);

	/** The one file on its way in, by name, once Sift has it and this user may be shown it. */
	arrivingFile = $state<{ id: string; name: string } | null>(null);

	/** How every task stands, off the newest answer to a read of the queue, whoever asked: the
	 * cards, Activity's rows and the line over a wall all draw this one page, so no two of them
	 * say two moments. */
	tasks = $state<JobsPage | null>(null);

	/* The reads of the queue in the order they were sent, and the newest one each fact is from: an
	   answer that comes back after a later one's is an older moment. */
	#sent = 0;
	#tasksFrom = 0;
	#importingFrom = 0;

	/** Say a read of the queue leaves now: its number, handed back with its answer. */
	sent(): number {
		this.#sent += 1;
		return this.#sent;
	}

	/** Take a page of the queue for what it says of the tasks. */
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

	/** How many downloads are fetching or waiting a turn they will get, counted apart from the
	 * rest of the arriving work. */
	downloading = $state(0);

	/** In-flight work that is not a download, however it got there. */
	working = $state(0);

	/* Whether a download has ended, landed or failed, since somebody last looked. */
	downloadFailed = $state(false);
	downloadSucceeded = $state(false);

	/** How many downloads are stopped waiting for somebody to hand over cookies. */
	waitingForCookies = $state(0);

	/** The Sites those are from, by name: none for a download that waits for the password instead. */
	sitesWaiting = $state<components['schemas']['SiteWaitingForCookies'][]>([]);

	/** How many Sites have saved cookies that have run out. */
	expiredCookies = $state(0);

	/** How many tasks are parked until somebody gives the password: a saved key sealed since Sift
	 * started. */
	passwordWanted = $state(0);

	/** What the rail's Downloads item counts, and it is the same number the screen's Cookies door
	 * wears: everything that would be fixed by walking through that door. */
	get cookiesWanted(): number {
		return this.waitingForCookies + this.expiredCookies;
	}

	/** Ask what is saved for each Site, and count what has run out. */
	async readCookies(): Promise<void> {
		if (this.#refused) return;
		try {
			const saved = await api.get<components['schemas']['ConnectionItem'][]>('/site-connections');
			this.expiredCookies = saved.filter((one) => one.state === 'expired').length;
		} catch {
			// See above.
		}
	}

	/** The Downloads rail dot: an outcome not yet seen, or none. */
	get downloadStatus(): 'error' | 'success' | 'none' {
		if (this.downloadFailed) return 'error';
		if (this.downloadSucceeded) return 'success';
		return 'none';
	}

	/** The outcomes have been seen: the dot goes out here immediately, and the rows are marked,
	 * so it is out in every other window too and a reload does not bring it back. */
	clearDownloadStatus(): void {
		this.downloadFailed = false;
		this.downloadSucceeded = false;
		void api.post('/downloads/seen', {}).catch(() => {
			// See above: the next read says what the rows say.
		});
	}

	/** Read what the Downloads row on the rail says, off the download rows. */
	async readDownloads(): Promise<void> {
		if (this.#refused) return;
		const turn = this.#turn;
		try {
			const waiting = untrack(() => this.waitingForCookies);
			const facts = await api.get<Glance>('/downloads/glance');
			if (turn !== this.#turn) return;
			this.glance(facts);
			// The first read, and every time the number of downloads stopped for cookies moves.
			if (!this.#askedAboutCookies || this.waitingForCookies !== waiting) {
				this.#askedAboutCookies = true;
				void this.readCookies();
			}
		} catch {
			// See above.
		}
	}

	/** Take one read of the Downloads row's facts. The seam, like `apply`: nothing here fetches. */
	glance(facts: Glance): void {
		this.downloading = facts.downloading;
		this.waitingForCookies = facts.waiting_for_cookies;
		this.sitesWaiting = facts.sites_waiting ?? [];
		this.downloadFailed = facts.failed_unseen > 0;
		this.downloadSucceeded = facts.landed_unseen > 0;
	}

	/** Rises each time work finishes. Anything drawing from the library can watch this and re-ask. */
	settled = $state(0);

	/** Rises on every read. For anything derived from the state below, which is not itself reactive. */
	pulse = $state(0);

	/** The queue's first page as it was last read, or null before the first one. */
	page = $state<JobsPage | null>(null);

	/** What went wrong reading it, in a sentence, or null. */
	problem = $state<string | null>(null);

	/** True once a read has succeeded and nothing has refused since. What a screen shows as "live". */
	live = $state(false);

	/* Set when the server says this account may not look, which is a stop rather than a hiccup. */
	#refused = false;

	/* The last read, kept apart so `landed` can answer about one job rather than the queue (see
	 * `landed` for why following a job's children would be wrong). */
	#active = new Set<string>();
	#seen = new Set<string>();
	/* Whether the saved cookies have been asked about at all yet. See `readCookies`. */
	#askedAboutCookies = false;

	/* How many scans were in flight at the last read. */
	#scanning = 0;

	/* The one read scheduled after the queue's last word. See `SETTLE_MS`. */
	#settling: ReturnType<typeof setTimeout> | null = null;

	/** Read it now, whether or not anything said to. */
	/** Forget a refusal, because somebody else is signed in now. */
	forgetRefusal(): void {
		this.#refused = false;
	}

	/* Which session a read was asked for. `stop` moves it, so a read still out is dropped. */
	#turn = 0;

	/* The feed's bells re-read the queue and the Downloads row at a walking pace: an import rings
	   the jobs bell every second, and each read is a request a task waits behind. Made on the
	   first bell, since the bells' module imports this one. */
	#queuePace: WalkingPace | null = null;
	#glancePace: WalkingPace | null = null;
	#importingPace: WalkingPace | null = null;

	/** The jobs bell: the queue and the Downloads row, each at a walking pace; and what is being
	 * imported on every beat of the feed, a read of its own that costs one count. */
	heardJobs(): void {
		this.#importingPace ??= new WalkingPace(() => this.readImporting(), TAKEN_EVERY_MS);
		this.#importingPace.bell();
		this.#queuePace ??= new WalkingPace(() => this.refresh());
		this.#queuePace.bell();
		this.heardDownloads();
	}

	/** Read what is being imported, without the page of tasks. */
	async readImporting(): Promise<void> {
		if (this.#refused) return;
		const turn = this.#turn;
		const sent = this.sent();
		try {
			const importing = await api.get<Importing>('/jobs/importing');
			if (turn === this.#turn) this.#import(importing, sent);
		} catch {
			// The page of tasks says it too, and says why where it can't be read.
		}
	}

	/** A downloads or settings bell: the Downloads row at a walking pace. */
	heardDownloads(): void {
		this.#glancePace ??= new WalkingPace(() => this.readDownloads());
		this.#glancePace.bell();
	}

	/** Ask nothing more for the session that is ending: the read due later, and any still out. */
	stop(): void {
		this.#queuePace?.stop();
		this.#glancePace?.stop();
		this.#importingPace?.stop();
		this.#queuePace = null;
		this.#glancePace = null;
		this.#importingPace = null;
		this.#turn += 1;
		this.#reads.forget();
		this.#settleOwed = false;
		if (this.#settling !== null) clearTimeout(this.#settling);
		this.#settling = null;
		this.live = false;
		this.#quiet();
	}

	/* One read at a time (see `OneRead`): the jobs bell rings for every job that moves, and the
	   rail, the grid and the unlock bar all follow this one store. */
	#reads = new OneRead(() => this.#readOnce());

	/* Whether a read still owed should settle (see `#settleLater`). */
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
			this.passwordWanted = page.password_wanted ?? 0;
			if (settle) this.#settleLater(page);
		} catch (error) {
			if (turn !== this.#turn) return;
			this.live = false;
			if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
				this.problem = NOT_AN_ADMIN;
				// Not an admin. There is nothing to come back for, and the counters go quiet rather
				// than keeping whatever they last held.
				this.#refused = true;
				this.#quiet();
				return;
			}
			this.problem = error instanceof ApiError ? error.message : UNREACHABLE;
		}
	}

	/** Read once more after the queue has gone quiet, where a pass shows work waiting and nothing
	 * outstanding: the count behind that word may be the one taken before the last job landed. */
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

	/** Stop saying anything is happening. Used when this account turns out not to be allowed. */
	#quiet(): void {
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

	/** Take one page of the queue and reduce it to what a screen needs. */
	apply(page: Counted): void {
		const before = this.busy;

		this.#active = new Set();
		if (this.#seen.size > REMEMBERED) this.#seen = new Set();

		for (const job of page.jobs) {
			this.#seen.add(job.id);
			if (IN_FLIGHT.has(job.state)) this.#active.add(job.id);
		}

		this.busy = page.jobs.filter(
			(job) => ARRIVING.has(job.type) && IN_FLIGHT.has(job.state)
		).length;
		/* The whole queue's, not this page's: a long queue's page can hold no running row. */
		this.working = page.working;
		this.pulse += 1;

		// Fewer than last time means some of it landed.
		if (this.busy < before) this.settled += 1;

		// A scan finishing re-asks the grid as well, for the files it linked back into view without
		// any arriving work to announce them (see `#scanning`).
		const scanningNow = page.jobs.filter(
			(job) => job.type === 'scan' && IN_FLIGHT.has(job.state)
		).length;
		if (scanningNow < this.#scanning) this.settled += 1;
		this.#scanning = scanningNow;
	}

	/** Whether one job itself is done with, deliberately NOT the work it went on to start. */
	landed(jobId: string): boolean {
		return this.#seen.has(jobId) && !this.#active.has(jobId);
	}
}

export const imports = new Imports();
