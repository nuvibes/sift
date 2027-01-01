import { accountTurn } from '$lib/shell/account-scoped';
import { isFinished, Queue } from '$lib/jobs/queue.svelte';
import { passTime } from '$lib/jobs/family';
import { ESTIMATING_FIRST_FILES } from '$lib/jobs/estimating';
import { asked, type PageAsk } from '$lib/grid/anchor';
import { api, ApiError } from '$lib/api/client';
import { hiddenMark } from '$lib/entity/art';
import type { components } from '$lib/api/schema';
import { filesNamed, type ToastWords } from '$lib/components/common/toast-pieces';
import { filesSaid } from '$lib/entity/entity-counts';
import { clock } from '$lib/shell/duration';

export const FACES_ENABLED_KEY = 'faces.enabled';

export const FACES_DEVICE_KEY = 'faces.device';

export type Attribution = 'matched' | 'suggested' | 'confirmed';
export type PileStatus = 'open' | 'ignored';

export type Sighting = components['schemas']['SightingView'];
export type RunWrite = components['schemas']['RunWrite'];

export type FaceGroup = components['schemas']['GroupCard'];

export type AppearancePage = components['schemas']['AppearancePage'];

export type FaceSettings = components['schemas']['FaceSettingsView'];

export const BLANK_PICTURE =
	'data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==';

export function blankOnRefusal(event: Event): void {
	const picture = event.currentTarget as HTMLImageElement;
	if (picture.src === BLANK_PICTURE) return;
	picture.src = BLANK_PICTURE;
}

export function cropUrl(face: { track_id: string; art?: string | null; locked?: boolean }): string {
	if (face.locked) return hiddenMark();
	const path = `/api/faces/${encodeURIComponent(face.track_id)}/crop`;
	return face.art ? `${path}?v=${encodeURIComponent(face.art)}` : path;
}

export function faceCoverUrl(trackId: string, art?: string | null): string {
	const path = `/api/faces/${encodeURIComponent(trackId)}/cover`;
	return art ? `${path}?v=${encodeURIComponent(art)}` : path;
}

async function quietly<T>(work: Promise<T>, fallback: T): Promise<T> {
	try {
		return await work;
	} catch (error) {
		if (error instanceof ApiError && (error.status === 404 || error.status === 409)) {
			return fallback;
		}
		throw error;
	}
}

export type FacesInFile = components['schemas']['FacesInFile'];

export async function facesOf(assetId: string): Promise<FacesInFile> {
	return quietly(api.get<FacesInFile>(`/assets/${encodeURIComponent(assetId)}/faces`), {
		faces: [],
		looked: true,
		why_not: null
	});
}

export const PILES_PER_PAGE = 24;

type FaceGroupPage = components['schemas']['GroupPage'];

export async function faceGroups(
	status: PileStatus,
	page: PageAsk = { limit: PILES_PER_PAGE, offset: 0 }
): Promise<FaceGroupPage> {
	return quietly(api.get<FaceGroupPage>('/faces/groups', { query: { status, ...asked(page) } }), {
		groups: [],
		total: 0,
		offset: 0
	});
}

export const FACES_PER_PAGE = 60;

type FaceGroupDetail = components['schemas']['GroupDetail'];

export async function faceGroup(
	pileId: string,
	page: PageAsk = { limit: FACES_PER_PAGE, offset: 0 },
	person?: string
): Promise<FaceGroupDetail> {
	return api.get<FaceGroupDetail>(`/faces/groups/${encodeURIComponent(pileId)}`, {
		query: person === undefined ? asked(page) : { ...asked(page), person }
	});
}

export const CROPS_ON_A_CARD = 12;

export const IDENTIFIED_PER_PAGE = 60;

export const IDENTIFIED_PEOPLE_PER_PAGE = 24;

export type IdentifiedPerson = components['schemas']['IdentifiedCard'];

type IdentifiedPeoplePage = components['schemas']['IdentifiedPage'];

export type StartersShow = 'only' | 'without';

export async function identifiedPeople(
	page: PageAsk = { limit: IDENTIFIED_PEOPLE_PER_PAGE, offset: 0 },
	starters: StartersShow | null = null,
	words = ''
): Promise<IdentifiedPeoplePage> {
	const query = {
		...asked(page),
		...(starters ? { starters } : {}),
		...(words.trim() ? { q: words.trim() } : {})
	};
	return quietly(api.get<IdentifiedPeoplePage>('/faces/identified/people', { query }), {
		people: [],
		total: 0,
		offset: 0,
		starters_only: 0,
		others: 0
	});
}

export const TO_CHECK_PER_PAGE = 24;

export type ToCheckItem = components['schemas']['ToCheckCard'];

export type ToCheckShow = 'waiting' | 'small' | 'ignored';

export type ToCheckKind = components['schemas']['ToCheckKind'];

export type MayBeGroup = ToCheckItem['groups'][number];

type ToCheckListing = components['schemas']['ToCheckPage'];

export async function toCheck(
	page: PageAsk = { limit: TO_CHECK_PER_PAGE, offset: 0 },
	show: ToCheckShow = 'waiting',
	kind?: ToCheckKind | readonly ToCheckKind[],
	words = ''
): Promise<ToCheckListing> {
	return quietly(
		api.get<ToCheckListing>('/faces/to-check', {
			query: { ...asked(page), show, kind, ...(words.trim() ? { q: words.trim() } : {}) }
		}),
		{
			items: [],
			total: 0,
			offset: 0,
			small_groups: 0,
			discarded_groups: 0
		}
	);
}

export async function confirmLookAlikes(
	personId: string,
	scope: RunWrite = { scope: 'all' }
): Promise<FacesDecided> {
	return api.post<FacesDecided>(`/faces/look-alikes/${encodeURIComponent(personId)}/confirm`, {
		body: scope
	});
}

export async function rejectLookAlikes(
	personId: string,
	scope: RunWrite = { scope: 'all' }
): Promise<FacesRefused> {
	return api.post<FacesRefused>(`/faces/look-alikes/${encodeURIComponent(personId)}/reject`, {
		body: scope
	});
}

export async function confirmGroups(
	personId: string,
	pileIds: readonly string[],
	trackIds: readonly string[]
): Promise<FacesDecided> {
	return api.post<FacesDecided>(`/faces/may-be/${encodeURIComponent(personId)}/confirm`, {
		body: { pile_ids: pileIds, track_ids: trackIds }
	});
}

export async function rejectGroups(
	personId: string,
	pileIds: readonly string[]
): Promise<FacesRefused> {
	return api.post<FacesRefused>(`/faces/may-be/${encodeURIComponent(personId)}/reject`, {
		body: { pile_ids: pileIds }
	});
}

export async function sayDifferent(personId: string, otherId: string): Promise<FacesRefused> {
	return api.post<FacesRefused>('/faces/different-people', {
		body: { person_id: personId, other_person_id: otherId }
	});
}

export const NAMED: readonly Attribution[] = ['matched', 'confirmed'];

export async function identifiedForPerson(
	personId: string,
	page: PageAsk = { limit: IDENTIFIED_PER_PAGE, offset: 0 },
	attribution?: readonly Attribution[]
): Promise<AppearancePage> {
	return api.get<AppearancePage>(`/faces/identified/people/${encodeURIComponent(personId)}`, {
		query: { ...asked(page), attribution }
	});
}

export type Strength = components['schemas']['RecognitionStrength'];

export async function recognitionOf(personId: string): Promise<Strength | null> {
	return quietly(
		api.get<Strength>(`/people/${encodeURIComponent(personId)}/recognition`),
		null as Strength | null
	);
}

export type ReferenceStrengths = components['schemas']['ReferenceStrengths'];

export async function referenceStrengths(): Promise<ReferenceStrengths | null> {
	return quietly(
		api.get<ReferenceStrengths>('/faces/references/strength'),
		null as ReferenceStrengths | null
	);
}

export function referenceVerdict(personId: string, strengths: ReferenceStrengths | null): string {
	return strengths?.verdicts[personId] ?? 'none';
}

export type FacesDecided = components['schemas']['FacesDecided'];

export type FacesRefused = components['schemas']['FacesRefused'];

export async function rejectNamed(
	personId: string,
	scope: RunWrite = { scope: 'all' }
): Promise<FacesRefused> {
	return api.post<FacesRefused>(`/faces/people/${encodeURIComponent(personId)}/reject-named`, {
		body: scope
	});
}

export async function nameFaces(
	trackIds: string[],
	who: { personId: string } | { name: string },
	wholeGroup = false
): Promise<FacesDecided> {
	return api.post<FacesDecided>('/faces/name', {
		body: {
			track_ids: trackIds,
			whole_group: wholeGroup,
			...('personId' in who ? { person_id: who.personId } : { name: who.name })
		}
	});
}

export async function setAsideFaces(trackIds: string[]): Promise<FacesDecided> {
	return api.post<FacesDecided>('/faces/set-aside', { body: { track_ids: trackIds } });
}

export type MovedFaces = components['schemas']['MovedFaces'];

export async function moveFaces(trackIds: string[], pileId: string | null): Promise<MovedFaces> {
	return api.post<MovedFaces>('/faces/move', {
		body: { track_ids: trackIds, pile_id: pileId }
	});
}

export async function removeFaces(trackIds: string[]): Promise<FacesDecided> {
	return api.post<FacesDecided>('/faces/remove', { body: { track_ids: trackIds } });
}

export async function acceptFaces(trackIds: string[]): Promise<FacesDecided> {
	return api.post<FacesDecided>('/faces/accept', { body: { track_ids: trackIds } });
}

export async function confirmFace(trackId: string, personId: string): Promise<void> {
	await api.post(`/faces/${encodeURIComponent(trackId)}/confirm`, {
		body: { person_id: personId }
	});
}

export async function rejectFace(trackId: string, personId: string): Promise<FacesRefused> {
	return api.post<FacesRefused>(`/faces/${encodeURIComponent(trackId)}/reject`, {
		body: { person_id: personId }
	});
}

export type SetAside = components['schemas']['GroupSetAside'];

export async function pileTrackIds(pileId: string): Promise<string[]> {
	const answer = await api.get<components['schemas']['PileTracks']>(
		`/faces/groups/${encodeURIComponent(pileId)}/tracks`
	);
	return answer.track_ids;
}

export async function ignoreGroup(pileId: string): Promise<SetAside> {
	return api.post<SetAside>(`/faces/groups/${encodeURIComponent(pileId)}/ignore`, {});
}

export async function restoreGroup(pileId: string): Promise<void> {
	await api.post(`/faces/groups/${encodeURIComponent(pileId)}/restore`);
}

export async function faceSettings(): Promise<FaceSettings | null> {
	return quietly(api.get<FaceSettings | null>('/faces/settings'), null);
}

export async function forgetFaces(): Promise<string> {
	const started = await api.post<components['schemas']['FetchStarted']>('/faces/forget');
	return started.job_id;
}

export async function fetchModels(again = false): Promise<string> {
	const started = await api.post<components['schemas']['FetchStarted']>(
		'/faces/weights/fetch',
		again ? { query: { again: true } } : {}
	);
	return started.job_id;
}

export async function scanLibrary(options: { everything?: boolean } = {}): Promise<string> {
	const started = await api.post<components['schemas']['FetchStarted']>('/faces/scan', {
		query: options.everything ? { force: true } : undefined
	});
	return started.job_id;
}

export async function regroupFaces(): Promise<string> {
	const started = await api.post<components['schemas']['FetchStarted']>('/faces/regroup');
	return started.job_id;
}

export const FETCHING_WEIGHTS = 'face_fetch_weights';

async function sweepState(startedId: string): Promise<{
	queueing: boolean;
	note: string | null;
	left: number;
	pages: string[];
}> {
	const page = await api.get<components['schemas']['JobsPage']>('/jobs', {
		query: { type: 'face_sweep', limit: SWEEP_PAGES_READ }
	});

	const started = page.jobs.find((one) => one.id === startedId);
	if (!started) return { queueing: false, note: null, left: 0, pages: [] };

	const ours = page.jobs.filter((one) => one.created_at >= started.created_at);
	const queueing = ours.some((one) => !isFinished(one.state));
	const last = ours
		.filter((one) => isFinished(one.state) && one.note)
		.sort((a, b) => b.created_at - a.created_at)[0];
	return {
		queueing,
		note: last?.note ?? null,
		left: await filesLeftToScan(),
		pages: ours.map((one) => one.id)
	};
}

const MOST_PAGES_COUNTED = 60;

const SWEEP_PAGES_READ = MOST_PAGES_COUNTED + 1;

async function filesThisRunQueued(pages: string[]): Promise<number | null> {
	return countThisRun(pages);
}

export interface Unread {
	key: string;
	id: string | null;
	name: string | null;
	why: string | null;
}

export async function troubleThisRun(
	pages: string[]
): Promise<{ failed: number; reason: string | null; file: Unread | null }> {
	const read = await readThisRun(pages, 'failed');
	const failed = read?.total ?? 0;
	if (!read || failed === 0) return { failed: 0, reason: null, file: null };
	const first = read.jobs[0];
	return {
		failed,
		reason: plainly(first?.error ?? null),
		file: failed === 1 && first ? unreadOf(first) : null
	};
}

function unreadOf(job: components['schemas']['JobView']): Unread {
	return {
		key: job.id,
		id: job.subject_id ?? null,
		name: job.subject ?? null,
		why: plainly(job.error ?? null)
	};
}

export async function unreadThisRun(
	pages: string[],
	limit: number,
	offset: number
): Promise<{ total: number; items: Unread[] }> {
	const items: Unread[] = [];
	let total = 0;
	for (const parent of pages) {
		const page = await api.get<components['schemas']['JobsPage']>('/jobs', {
			query: {
				type: 'face_scan',
				parent_id: parent,
				state: 'failed',
				limit: Math.max(1, limit - items.length),
				offset: Math.max(0, offset - total)
			}
		});
		const wanted = Math.min(limit - items.length, Math.max(0, total + page.total - offset));
		items.push(...page.jobs.slice(0, Math.max(0, wanted)).map(unreadOf));
		total += page.total;
	}
	return { total, items };
}

function plainly(error: string | null): string | null {
	return error === null ? null : error.replace(/^[A-Z][A-Za-z0-9_]*:\s*/, '');
}

async function countThisRun(pages: string[], state?: string): Promise<number | null> {
	return (await readThisRun(pages, state))?.total ?? null;
}

async function readThisRun(
	pages: string[],
	state?: string
): Promise<Pick<components['schemas']['JobsPage'], 'total' | 'jobs'> | null> {
	if (pages.length === 0 || pages.length > MOST_PAGES_COUNTED) return null;
	const read = await Promise.all(
		pages.map((parent) =>
			api
				.get<components['schemas']['JobsPage']>('/jobs', {
					query: { type: 'face_scan', parent_id: parent, limit: 1, ...(state ? { state } : {}) }
				})
				.catch(() => null)
		)
	);
	return {
		total: read.reduce((all, one) => all + (one?.total ?? 0), 0),
		jobs: read.flatMap((one) => one?.jobs ?? [])
	};
}

async function filesLeftToScan(): Promise<number> {
	const counts = await Promise.all(
		['queued', 'running'].map((state) =>
			api
				.get<components['schemas']['JobsPage']>('/jobs', {
					query: { type: 'face_scan', state, limit: 1 }
				})
				.then((page) => page.total)
				.catch(() => 0)
		)
	);
	return counts.reduce((all, one) => all + one, 0);
}

export async function stopScanning(startedId: string): Promise<void> {
	await api.post(`/jobs/${startedId}/cancel`);
	sweep.stopped();
}

const MOST_NAMED = 21;

const WATCH_EVERY = 2000;

const MEASURE_EVERY = 5000;

class Sweep {
	jobId = $state<string | null>(null);
	left = $state(0);
	total = $state<number | null>(null);
	queueing = $state(false);
	failed = $state(0);
	problem = $state<string | null>(null);
	unread = $state.raw<Unread | null>(null);
	#pages: string[] = [];

	readUnread(limit: number, offset: number): Promise<{ total: number; items: Unread[] }> {
		return unreadThisRun(this.#pages, limit, offset);
	}

	get done(): number {
		return this.total ? Math.max(0, Math.min(this.total, this.total - this.left)) : 0;
	}

	get scanned(): number {
		return Math.max(0, this.done - this.failed);
	}

	#activity = new Queue();
	#askedAt = 0;

	get timeLeft(): string {
		return passTime(this.#activity.page, 'identify') ?? ESTIMATING_FIRST_FILES;
	}

	async #measure(): Promise<void> {
		const now = Date.now();
		if (now - this.#askedAt < MEASURE_EVERY) return;
		this.#askedAt = now;
		await this.#activity.refresh();
	}

	#generation = 0;
	#say: ((message: ToastWords) => void) | null = null;

	announceWith(say: (message: ToastWords) => void): void {
		this.#say = say;
	}

	follow(jobId: string): void {
		this.jobId = jobId;
		this.left = 0;
		this.total = null;
		this.queueing = true;
		this.failed = 0;
		this.problem = null;
		this.unread = null;
		this.#pages = [];
		this.#askedAt = 0;
		this.#generation += 1;
		void this.#watch(this.#generation, jobId);
	}

	async resume(): Promise<void> {
		if (this.jobId) return;
		const root = await runningSweepRoot().catch(() => null);
		if (root && !this.jobId) this.follow(root);
	}

	stopped(): void {
		this.#generation += 1;
		this.jobId = null;
		this.queueing = false;
	}

	async #unreadSaid(): Promise<ToastWords> {
		const read = await this.readUnread(MOST_NAMED, 0).catch(() => null);
		const files = (read?.items ?? []).map((one) => ({ id: one.id ?? '', name: one.name ?? '' }));
		const why = this.problem ? ` ${this.problem}` : '';
		if (!files.some((one) => one.id && one.name))
			return `Sift couldn't open ${filesSaid(this.failed)}.${why}`;
		return [
			...filesNamed(
				files.map((one) => (one.id ? one : { ...one, name: '' })),
				this.failed
			),
			` couldn't be opened.${why}`
		];
	}

	#finished(note: string | null): string {
		if (this.total === 0 && note) return note;
		const done = 'Sift finished scanning your library.';
		if (this.total === null || this.total === 0) return done;
		return `${done} ${this.total} ${this.total === 1 ? 'file was' : 'files were'} looked at.`;
	}

	async #watch(mine: number, startedId: string): Promise<void> {
		const turn = accountTurn();
		for (;;) {
			await new Promise((resume) => setTimeout(resume, WATCH_EVERY));
			if (mine !== this.#generation) return;
			if (turn !== accountTurn()) return this.stopped();
			const state = await sweepState(startedId).catch(() => null);
			if (mine !== this.#generation) return;
			if (!state) {
				this.jobId = null;
				return;
			}
			this.queueing = state.queueing;
			this.left = state.left;
			this.#pages = state.pages;
			if (!state.queueing && this.total === null) {
				this.total = await filesThisRunQueued(state.pages).catch(() => null);
			}
			await this.#measure();
			const trouble = await troubleThisRun(state.pages).catch(() => null);
			if (trouble) {
				this.failed = trouble.failed;
				this.problem = trouble.reason;
				this.unread = trouble.file;
			}
			if (state.queueing || state.left > 0) continue;
			this.jobId = null;
			const still = await faceSettings().catch(() => null);
			if (still && !still.enabled) {
				this.#say?.(
					'Facial recognition was turned off before Sift checked every file. Sift keeps the faces it already found.'
				);
				return;
			}
			this.#say?.(this.failed > 0 ? await this.#unreadSaid() : this.#finished(state.note));
			return;
		}
	}
}

export const sweep = new Sweep();

export { describeWait } from '$lib/jobs/waiting';

async function runningSweepRoot(): Promise<string | null> {
	const page = await api.get<components['schemas']['JobsPage']>('/jobs', {
		query: { type: 'face_sweep', limit: SWEEP_PAGES_READ }
	});
	if (page.jobs.length === 0) return null;

	const newest = (rows: typeof page.jobs) =>
		[...rows].sort((a, b) => b.created_at - a.created_at)[0];
	let anchor = newest(page.jobs.filter((one) => !isFinished(one.state)));
	if (!anchor) {
		if ((await filesLeftToScan()) === 0) return null;
		anchor = newest(page.jobs);
	}
	if (!anchor) return null;

	const byId = new Map(page.jobs.map((one) => [one.id, one]));
	const seen = new Set<string>();
	let root = anchor;
	while (root.parent_id && byId.has(root.parent_id) && !seen.has(root.id)) {
		seen.add(root.id);
		root = byId.get(root.parent_id) as (typeof page.jobs)[number];
	}
	return root.id;
}

export function formatRange(startedMs: number, endedMs: number): string {
	const start = formatMoment(startedMs);
	return endedMs > startedMs ? `${start} – ${formatMoment(endedMs)}` : start;
}

function formatMoment(ms: number): string {
	return clock(ms / 1000);
}

export type KnownPerson = components['schemas']['KnownPerson'];
type KnownPeople = components['schemas']['KnownPeople'];

export async function knownPeople(
	query: string,
	signal?: AbortSignal,
	page?: { limit: number; offset: number }
): Promise<{ items: KnownPerson[]; total: number; shareable: number; declined?: string }> {
	const paged = page ? { limit: String(page.limit), offset: String(page.offset) } : {};
	return api
		.get<KnownPeople>('/faces/known', { query: { q: query, ...paged }, signal })
		.then((answer) => ({ ...answer, shareable: answer.shareable ?? 0 }))
		.catch((error: unknown) => {
			if (!(error instanceof ApiError && error.status === 409)) throw error;
			return { items: [], total: 0, shareable: 0, declined: error.detail ?? error.message };
		});
}

export type StartersOffer = components['schemas']['StartersOffer'];
export type StartersQueued = components['schemas']['StartersQueued'];

export async function startersOffer(): Promise<StartersOffer> {
	return api.get<StartersOffer>('/faces/starters');
}

export async function useStarters(): Promise<StartersQueued> {
	return api.post<StartersQueued>('/faces/starters');
}
