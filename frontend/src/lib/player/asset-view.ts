import { goto, pushState, replaceState } from '$app/navigation';
import { page } from '$app/state';
import { screenBar } from '$lib/components/shell/screen-bar.svelte';
import type { OpenedFrom, SittingPlace } from '$lib/player/sitting.svelte';
import { run, Walk, type WalkSource } from '$lib/player/run.svelte';
import { api, isMissing } from '$lib/api/client';
import { planFor, type PlaybackPlan } from '$lib/player/playback';
import type { components } from '$lib/api/schema';
import { noteSearchOpen } from '$lib/shell/visits';
import { jobChanges, libraryChanges } from '$lib/library/changes.svelte';

interface AssetModalState {
	asset: string;
	direct?: boolean;
	at?: number;
	until?: number;
}

let sequence: Neighbour[] = [];

export interface Continues {
	from: number;
	total: number;
	shuffles: boolean;
	fetch(offset: number, limit: number, order?: RunOrder): Promise<Neighbour[]>;
	locate?(id: string): Promise<number | null>;
}

export interface RunOrder {
	seed: number;
}

let continues: Continues | null = null;

interface Reading {
	next: number;
	block: Promise<number> | null;
}

let reading: Reading = { next: 0, block: null };

const strangers = new Set<string>();

const BLOCK = 60;

interface Neighbour {
	id: string;
	runs: boolean;
}

export function openAsset(
	id: string,
	among: Neighbour[] = [],
	at?: number,
	until?: number,
	more: Continues | null = null,
	loop: string | null = null
): void {
	sequence = among;
	continues = more;
	reading = { next: (more?.from ?? 0) + among.length, block: null };
	strangers.clear();
	ahead = null;
	planBeside(id);
	run.reset();
	openedLoop = loop === null ? null : { file: id, loop };
	noteSearchOpen(page.route.id, page.url.searchParams, id);
	push(id, at, until);
}

export const OPENED_FROM: Readonly<Record<string, OpenedFrom>> = {
	'/browse': 'library',
	'/favorites': 'favorites',
	'/recent': 'recent',
	'/loops': 'loops',
	'/people/[id]': 'person',
	'/sites/[id]': 'site',
	'/tags/[id]': 'tag',
	'/collections/[id]': 'collection',
	'/photo-sets/[id]': 'photo_set',
	'/songs/[id]': 'song',
	'/organize': 'organize',
	'/organize/[queue]': 'organize',
	'/organize/[queue]/[id]': 'organize',
	'/organize/may-be/[person]/[pile]': 'organize',
	'/downloads': 'downloads',
	'/hidden': 'hidden',
	'/start': 'start',
	'/asset/[id]': 'link',
	'/insights': 'insights',
	'/insights/stats': 'insights',
	'/insights/recaps': 'insights',
	'/insights/recaps/[id]': 'insights'
};

export const NAMES_ITS_THING: ReadonlySet<OpenedFrom> = new Set([
	'person',
	'site',
	'tag',
	'collection',
	'photo_set',
	'song'
]);

export const OPENS_NO_FILE: readonly string[] = [
	'/library',
	'/more',
	'/remote',
	'/collections',
	'/collections/new',
	'/connect',
	'/design',
	'/design/bar',
	'/design/charts',
	'/design/saved-filters',
	'/design/insights',
	'/library-location',
	'/locked',
	'/invite',
	'/login',
	'/people',
	'/people/new',
	'/photo-sets',
	'/photo-sets/new',
	'/popout',
	'/settings/[[section]]',
	'/setup',
	'/sites',
	'/sites/new',
	'/songs',
	'/songs/new',
	'/swap',
	'/tags',
	'/tags/new',
	'/theater'
];

let openedLoop: { file: string; loop: string } | null = null;

const AN_ID = /^[0-9A-HJKMNP-TV-Z]{26}$/;

type Behind = Pick<SittingPlace, 'opened_from' | 'opened_from_id' | 'searched'>;

function openedFrom(): Behind {
	const route = page.route.id;
	if (route === null) return { opened_from: 'other' };
	if (route === '/browse') {
		const words = (page.url.searchParams.get('q') ?? '').trim();
		if (words) return { opened_from: 'search', searched: words };
		const folder = page.url.searchParams.get('in') ?? '';
		if (AN_ID.test(folder)) return { opened_from: 'folder', opened_from_id: folder };
	}
	const word = OPENED_FROM[route] ?? 'other';
	if (!NAMES_ITS_THING.has(word)) return { opened_from: word };
	const thing = page.params.id ?? '';
	return { opened_from: word, opened_from_id: AN_ID.test(thing) ? thing : null };
}

export function panelPlace(id: string): SittingPlace {
	return {
		screen: 'panel',
		...openedFrom(),
		loop: openedLoop?.file === id ? openedLoop.loop : null,
		kept_filter: screenBar.keptInForce
	};
}

export function reopenAsset(id: string, at?: number): void {
	push(id, at);
}

export function runGoesOn(id: string, { pictures = false }: { pictures?: boolean } = {}): boolean {
	if (continues && continues.total > sequence.length - strangers.size) return true;
	return sequence.some((each) => (each.runs || pictures) && each.id !== id);
}

function push(id: string, at?: number, until?: number): void {
	const moment = at === undefined ? '' : `?t=${at}${until === undefined ? '' : `&until=${until}`}`;
	takeDismissal();
	pushState(`/asset/${id}${moment}`, { asset: id, at, until } satisfies AssetModalState);
}

export function showStranger(id: string, from: string | null, runs: boolean): void {
	if (indexOf(id) < 0) {
		const after = from === null ? -1 : indexOf(from);
		sequence.splice(after + 1, 0, { id, runs });
		strangers.add(id);
	}
	const walk = run.shuffle ? run.walk : null;
	if (walk && from !== null && walk.holds(from) && !walk.holds(id)) walk.detour = id;
	showAsset(id);
}

export function forgetAsset(id: string): void {
	const at = indexOf(id);
	if (at >= 0) sequence.splice(at, 1);
	if (at >= 0 && !strangers.delete(id) && continues) {
		continues = { ...continues, total: continues.total - 1 };
		reading.next -= 1;
	}
	run.walk?.forget(id);
	ahead = null;
}

export function showAsset(id: string): void {
	replaceState(`/asset/${id}`, { asset: id, direct: page.state.direct } satisfies AssetModalState);
	if (ahead?.next !== id || ahead.plan === null) planBeside(id);
}

export function enterAsset(
	id: string,
	at?: number,
	until?: number,
	{ cold = true }: { cold?: boolean } = {}
): void {
	takeDismissal();
	openedLoop = null;
	replaceState('', { asset: id, at, until, direct: cold } satisfies AssetModalState);
}

export function leaveAssetPanel(): void {
	if (page.state.direct) {
		void goto('/browse');
		return;
	}
	history.back();
}

export function openAssetInstead(event: MouseEvent, id: string, among: Neighbour[] = []): void {
	if (event.defaultPrevented) return;
	if (event.button !== 0) return;
	if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
	event.preventDefault();
	openAsset(id, among);
}

export function neighboursOf(id: string): { previous: string | null; next: string | null } {
	const at = indexOf(id);
	if (at < 0) return { previous: null, next: null };
	return {
		previous: at > 0 ? sequence[at - 1].id : null,
		next: at < sequence.length - 1 ? sequence[at + 1].id : null
	};
}

export function placeInList(id: string): { at: number; of: number } | null {
	void run.relisted;
	const index = indexOf(id);
	if (run.shuffle || continues === null || index < 0 || strangers.has(id)) return null;
	const before = sequence.slice(0, index).filter((each) => !strangers.has(each.id)).length;
	return { at: continues.from + before + 1, of: continues.total };
}

export function nextPlayableAfter(id: string): string | null {
	const at = indexOf(id);
	if (at < 0) return null;
	for (let index = at + 1; index < sequence.length; index += 1) {
		if (sequence[index].runs) return sequence[index].id;
	}
	return null;
}

export async function playOnAfter(id: string): Promise<string | null> {
	const straight = nextPlayableAfter(id);
	if (straight !== null) return straight;

	while (continues && reading.next < continues.total) {
		const got = await fetchMore();
		if (got === 0) break;
		const next = nextPlayableAfter(id);
		if (next !== null) return next;
	}

	const first = sequence.find((each) => each.runs);
	if (!first) return null;
	if (first.id !== id) return first.id;
	const another = sequence.find((each) => each.runs && each.id !== id);
	return another ? another.id : first.id;
}

function fetchMore(): Promise<number> {
	const list = reading;
	list.block ??= readBlock(list).finally(() => (list.block = null));
	return list.block;
}

async function readBlock(list: Reading): Promise<number> {
	if (!continues) return 0;
	let got: Neighbour[] = [];
	try {
		got = await continues.fetch(list.next, BLOCK);
	} catch {
		return 0;
	}
	if (reading !== list) return 0;
	list.next += got.length;
	const held = new Set(sequence.map((each) => each.id));
	const fresh = got.filter((each) => !held.has(each.id));
	sequence = [...sequence, ...fresh];
	return got.length;
}

function walkSource(): WalkSource {
	const more = continues;
	const whole = more === null || (more.from <= 0 && reading.next >= more.total);
	return {
		held: [...sequence],
		more:
			whole || more === null
				? null
				: {
						total: more.total,
						shuffled: more.shuffles
							? (offset, limit, seed) => more.fetch(offset, limit, { seed })
							: null,
						inOrder: (offset, limit) => more.fetch(offset, limit)
					}
	};
}

function walkFrom(id: string): Walk | null {
	if (!run.shuffle) return null;
	if (run.walk?.holds(id)) return run.walk;
	const at = indexOf(id);
	if (at < 0) return null;
	run.walk = new Walk(sequence[at], walkSource());
	return run.walk;
}

function walkHolding(id: string): Walk | null {
	const walk = run.shuffle ? run.walk : null;
	return walk?.holds(id) ? walk : null;
}

export function canStepForward(id: string): boolean {
	void run.relisted;
	if (!run.shuffle) return neighboursOf(id).next !== null;
	const walk = walkHolding(id);
	if (walk) return walk.goesOn;
	if (indexOf(id) < 0) return false;
	return sequence.length > 1 || (continues !== null && continues.total > 1);
}

export function canStepBack(id: string): boolean {
	void run.relisted;
	if (!run.shuffle) return neighboursOf(id).previous !== null;
	return walkHolding(id)?.canStepBack(id) ?? false;
}

export function toggleShuffle(onScreen: string | null): void {
	const walk = run.walk;
	run.toggle();
	if (run.shuffle || onScreen === null || indexOf(onScreen) >= 0) return;
	const after = walk === null ? -1 : indexOf(walk.start.id);
	const runs = walk?.runsOf(onScreen) ?? true;
	sequence.splice(after + 1, 0, { id: onScreen, runs });
	strangers.add(onScreen);
	run.moved();
	void findInList(onScreen);
}

async function findInList(id: string): Promise<void> {
	const more = continues;
	if (more?.locate === undefined) return;
	let at: number | null = null;
	try {
		at = await more.locate(id);
	} catch {
		at = null;
	}
	if (at === null || continues !== more || run.shuffle) return;
	const from = Math.max(0, at - Math.floor(BLOCK / 2));
	let block: Neighbour[] = [];
	try {
		block = await more.fetch(from, BLOCK);
	} catch {
		block = [];
	}
	if (continues !== more || run.shuffle || !block.some((each) => each.id === id)) return;
	sequence = block;
	strangers.clear();
	continues = { ...more, from };
	reading = { next: from + block.length, block: null };
	run.moved();
}

export async function stepForward(id: string): Promise<string | null> {
	const walk = walkFrom(id);
	if (walk) return walk.next(id, { pictures: true });
	return run.shuffle ? null : neighboursOf(id).next;
}

export function stepBack(id: string): string | null {
	if (!run.shuffle) return neighboursOf(id).previous;
	return walkHolding(id)?.previous(id) ?? null;
}

export async function playOn(id: string, rule: EndRule = {}): Promise<string | null> {
	const held = ahead;
	if (held === null || held.key !== aheadKey(id, rule) || run.shuffle) return findNext(id, rule);
	const to = await held.to;
	if (to === null || held.next !== to || held.passOver === null) return to;
	if (held.passOver === 'locked') return findNext(to, rule);
	forgetAsset(to);
	return findNext(id, rule);
}

async function findNext(
	id: string,
	{ pictures = false, wraps = true }: EndRule
): Promise<string | null> {
	const walk = walkFrom(id);
	if (walk) return walk.next(id, { pictures, wraps });
	return (pictures ? neighboursOf(id).next : null) ?? (await playOnAfter(id));
}

interface EndRule {
	pictures?: boolean;
	wraps?: boolean;
}

type AssetDetail = components['schemas']['AssetDetail'];

interface Ahead {
	key: string;
	to: Promise<string | null>;
	next: string | null;
	record: AssetDetail | null;
	bells: number;
	plan: PlaybackPlan | null;
	passOver: 'gone' | 'locked' | null;
}

export function bellsRung(): number {
	return libraryChanges.generation + jobChanges.generation;
}

interface HeldRecord {
	record: AssetDetail;
	stale: boolean;
}

let ahead: Ahead | null = null;

function aheadKey(id: string, { pictures = false, wraps = true }: EndRule): string {
	return [id, pictures, wraps, run.shuffle, run.relisted].join(' ');
}

export function lookAhead(id: string, rule: EndRule = {}): void {
	const key = aheadKey(id, rule);
	if (ahead?.key === key) return;
	const walk = walkFrom(id);
	const { pictures = false, wraps = true } = rule;
	const where = walk ? walk.peek(id, { pictures, wraps }) : findNext(id, rule);
	const held: Ahead = {
		key,
		to: where,
		next: null,
		record: null,
		bells: 0,
		plan: null,
		passOver: null
	};
	ahead = held;
	void held.to
		.then(async (to) => {
			if (to === null || to === id || ahead !== held) return;
			held.next = to;
			held.bells = bellsRung();
			const record = await api.get<AssetDetail>(`/assets/${to}`);
			if (ahead !== held) return;
			held.record = record;
			if (record.concealed) held.passOver = 'locked';
			if (record.media_type === 'video' && !record.concealed) held.plan = await planFor(to);
		})
		.catch((error: unknown) => {
			if (ahead === held && held.next !== null && isMissing(error)) held.passOver = 'gone';
		});
}

export function takeRecord(id: string): HeldRecord | null {
	if (ahead === null || ahead.next !== id || ahead.record === null) return null;
	const record = ahead.record;
	ahead.record = null;
	return { record, stale: bellsRung() !== ahead.bells };
}

let beside: { id: string; plan: Promise<PlaybackPlan> } | null = null;

function planBeside(id: string): void {
	beside = null;
	if (!sequence.some((each) => each.id === id && each.runs)) return;
	const plan = planFor(id);
	plan.catch(() => undefined);
	beside = { id, plan };
}

export function takePlan(id: string): PlaybackPlan | Promise<PlaybackPlan> | null {
	if (beside?.id === id) {
		const asked = beside.plan;
		beside = null;
		return asked;
	}
	if (ahead === null || ahead.next !== id || ahead.plan === null) return null;
	const plan = ahead.plan;
	ahead.plan = null;
	return plan;
}

export function dropAhead(): void {
	ahead = null;
}

export async function stepAwayFrom(deleted: string): Promise<string | null> {
	const walk = walkHolding(deleted);
	if (walk) {
		forgetAsset(deleted);
		return (await walk.next(deleted, { pictures: true })) ?? walk.previous(deleted);
	}
	const { previous, next } = neighboursOf(deleted);
	forgetAsset(deleted);
	return next ?? previous;
}

function indexOf(id: string): number {
	return sequence.findIndex((each) => each.id === id);
}

let dismissing = false;

export function dismissingAsset(): void {
	dismissing = true;
	sequence = [];
	continues = null;
	reading = { next: 0, block: null };
	ahead = null;
	beside = null;
}

export function takeDismissal(): boolean {
	const was = dismissing;
	dismissing = false;
	return was;
}
