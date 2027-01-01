import { untrack } from 'svelte';
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { readStored, writeStored, clearStored } from '$lib/shell/remembered.svelte';
import { session } from '$lib/shell/session.svelte';
import { vault } from '$lib/shell/vault.svelte';
import {
	arrivals,
	libraryChanges,
	RE_ASKED_EVERY_MS,
	TAKEN_EVERY_MS
} from '$lib/library/changes.svelte';
import {
	facetRoute,
	facetsFor,
	rememberFacetNames,
	type FacetCounts as Counted,
	type FacetValue,
	type Subject
} from './facet-labels';
import { ableTo, screenBar } from './screen-bar.svelte';
import { countriesMatching } from '$lib/people/countries';
import { refusalIn, unreadIn, unreadSays } from '$lib/search/refusal';

type Query = Record<string, string | string[]>;

type Columns = components['schemas']['FacetColumns'];

export interface FacetQuestion {
	noun: Subject;
	facets: readonly string[];
	query: Query;
	within?: Query;
}

export const COLUMNS = 5;

const MOST_VALUES = 200;

const COLUMNS_KEY = 'sift.filters.columns';

export function columnsKey(noun: Subject): string {
	return `${COLUMNS_KEY}.${noun}`;
}

export function offeredFacets(noun: Subject, fixed: readonly string[] = []) {
	return facetsFor(noun).filter(
		(one) => (!one.admin || session.isAdmin) && !fixed.includes(one.key)
	);
}

export function isASpan(noun: Subject, key: string): boolean {
	return facetsFor(noun).some((one) => one.key === key && one.span === true);
}

function movedToTheFileWall(): void {
	const old = readStored(COLUMNS_KEY);
	if (old === null) return;
	if (readStored(columnsKey('asset')) === null) writeStored(columnsKey('asset'), old);
	clearStored(COLUMNS_KEY);
}

export function rememberedColumns(noun: Subject, fixed: readonly string[] = []): string[] {
	const offered = offeredFacets(noun, fixed).map((one) => one.key);
	const firstFive = offered.slice(0, COLUMNS);
	movedToTheFileWall();
	const stored = readStored(columnsKey(noun));
	if (!stored) return firstFive;
	const kept: string[] = [];
	for (const key of stored.split(',')) {
		if (offered.includes(key) && !kept.includes(key)) kept.push(key);
	}
	for (const key of firstFive) {
		if (kept.length >= COLUMNS) break;
		if (!kept.includes(key)) kept.push(key);
	}
	return kept.slice(0, COLUMNS);
}

export function columnQuery(question: FacetQuestion, facet: string): Query {
	const { [facet]: _mine, ...rest } = question.query;
	const out: Query = { ...rest };
	for (const [name, value] of Object.entries(question.within ?? {})) {
		const held = [...new Set([out[name] ?? [], value].flat())];
		out[name] = held.length === 1 ? held[0] : held;
	}
	return out;
}

function inNameOrder(query: Query): [string, string | string[]][] {
	return Object.entries(query).sort(([name], [other]) => name.localeCompare(other));
}

function keyOf(question: FacetQuestion): string {
	const asked = [question.query, question.within ?? {}].map(inNameOrder);
	return JSON.stringify([vault.generation, question.noun, question.facets, asked]);
}

const COLUMNS_PER_REQUEST = 16;

export function columnGroups(question: FacetQuestion): string[][] {
	if (question.noun !== 'asset') return question.facets.map((facet) => [facet]);
	const groups = new Map<string, string[]>();
	for (const facet of question.facets) {
		const same = JSON.stringify(inNameOrder(columnQuery(question, facet)));
		groups.set(same, [...(groups.get(same) ?? []), facet]);
	}
	return [...groups.values()].flatMap((group) => {
		const cut: string[][] = [];
		for (let at = 0; at < group.length; at += COLUMNS_PER_REQUEST) {
			cut.push(group.slice(at, at + COLUMNS_PER_REQUEST));
		}
		return cut;
	});
}

interface Column {
	facet: string;
	values: FacetValue[] | null;
	refused: string | null;
	unread: string[];
}

async function counted(
	question: FacetQuestion,
	facets: string[],
	signal: AbortSignal,
	most: (filters: number) => void
): Promise<Column[]> {
	async function filesColumns(query: Record<string, unknown>): Promise<Counted[]> {
		const answer = await api.get<Columns>('/assets/facets/columns', {
			query: { ...query, facet: facets },
			signal
		});
		if (answer.most_filters) most(answer.most_filters);
		return answer.columns;
	}
	try {
		const query = { ...columnQuery(question, facets[0]), limit: MOST_VALUES };
		const columns =
			question.noun === 'asset'
				? await filesColumns(query)
				: [
						await api.get<Counted>(facetRoute(question.noun), {
							query: { ...query, facet: facets[0] },
							signal
						})
					];
		const unclaimed = columns.filter((one) => !facets.includes(one.facet));
		return facets.map((facet) => {
			const answered = columns.find((one) => one.facet === facet) ?? unclaimed.shift();
			const refused = refusalIn(answered?.problems);
			if (refused !== null) return { facet, values: null, refused, unread: [] };
			const values = answered?.values ?? [];
			rememberFacetNames(facet, values);
			return { facet, values, refused, unread: unreadIn(answered?.problems).map(unreadSays) };
		});
	} catch {
		return facets.map((facet) => ({ facet, values: null, refused: null, unread: [] }));
	}
}

const SEARCHED_ON_THE_SERVER: readonly string[] = [
	'in',
	'tags',
	'people',
	'sites',
	'collections',
	'photo_sets',
	'songs',
	'network',
	'nationality'
];

const SEARCHED_ON_A_WALL: Partial<Record<Subject, readonly string[]>> = {
	person: ['tags', 'country'],
	site: ['parent', 'tags'],
	tag: ['parent'],
	collection: ['tags'],
	photo_set: ['tags'],
	song: ['artists']
};

const CODED: Partial<Record<Subject, Record<string, (text: string) => string[]>>> = {
	asset: { nationality: countriesMatching },
	person: { country: countriesMatching }
};

export function searchedOnTheServer(noun: Subject, facet: string): boolean {
	const searched = noun === 'asset' ? SEARCHED_ON_THE_SERVER : SEARCHED_ON_A_WALL[noun];
	return searched?.includes(facet) ?? false;
}

export async function matching(
	question: FacetQuestion,
	facet: string,
	text: string,
	signal: AbortSignal
): Promise<FacetValue[]> {
	const coded = CODED[question.noun]?.[facet];
	const codes = coded?.(text) ?? [];
	if (coded && codes.length === 0) return [];
	const searched = coded ? { among: codes } : { match: text };
	const query = { ...columnQuery(question, facet), limit: MOST_VALUES, facet, ...searched };
	const { values } = await api.get<Counted>(facetRoute(question.noun), { query, signal });
	rememberFacetNames(facet, values);
	return values;
}

function supersedes(older: FacetQuestion, newer: FacetQuestion): boolean {
	return (
		older.noun === newer.noun &&
		older.facets.length === newer.facets.length &&
		older.facets.every((facet, at) => newer.facets[at] === facet) &&
		keyOf(older) !== keyOf(newer)
	);
}

function bells(): string {
	return `${libraryChanges.generation}|${arrivals.generation}`;
}

interface Held {
	counts: Record<string, FacetValue[]>;
	failed: readonly string[];
	refusal: string | null;
	unread: readonly string[];
	bells: string;
	takings: number;
	at: number;
}

export { RE_ASKED_EVERY_MS };

const KEEP_AT_MOST = 24;

export class FacetCountStore {
	most = $state<number | null>(null);
	#held = $state<Record<string, Held>>({});
	#order: string[] = [];
	#asking: string | null = null;
	#waiting: FacetQuestion | null = null;
	#later: FacetQuestion | null = null;
	#timer: ReturnType<typeof setTimeout> | null = null;
	#abort: AbortController | null = null;
	#asked: FacetQuestion | null = null;

	answerTo(question: FacetQuestion): Record<string, FacetValue[]> | undefined {
		return this.#held[keyOf(question)]?.counts;
	}

	failedOf(question: FacetQuestion): readonly string[] {
		return this.#held[keyOf(question)]?.failed ?? [];
	}

	refusalOf(question: FacetQuestion): string | null {
		return this.#held[keyOf(question)]?.refusal ?? null;
	}

	unreadOf(question: FacetQuestion): readonly string[] {
		return this.#held[keyOf(question)]?.unread ?? [];
	}

	ask(question: FacetQuestion): void {
		untrack(() => this.#ask(question));
	}

	#ask(question: FacetQuestion): void {
		if (question.facets.length === 0) return;
		const key = keyOf(question);
		const now = bells();
		const held = this.#held[key];
		const current = held?.bells === now && held.failed.length === 0;
		if (current || this.#asking === `${key}|${now}`) return;
		const taken = held !== undefined && held.takings !== libraryChanges.takings;
		const every = taken ? TAKEN_EVERY_MS : RE_ASKED_EVERY_MS;
		if (held !== undefined && Date.now() - held.at < every) {
			this.#later = question;
			if (taken) this.#stopWaiting();
			this.#timer ??= setTimeout(
				() => {
					this.#timer = null;
					const next = this.#later;
					this.#later = null;
					if (next !== null) this.#ask(next);
				},
				held.at + every - Date.now()
			);
			return;
		}
		if (this.#asking !== null) {
			this.#waiting = question;
			if (this.#asked !== null && supersedes(this.#asked, question)) this.#abort?.abort();
			return;
		}
		this.#asking = `${key}|${now}`;
		void this.#fetch(question, key, now);
	}

	#stopWaiting(): void {
		if (this.#timer !== null) clearTimeout(this.#timer);
		this.#timer = null;
	}

	async #fetch(question: FacetQuestion, key: string, now: string): Promise<void> {
		const { takings } = libraryChanges;
		const abort = new AbortController();
		this.#abort = abort;
		this.#asked = question;
		try {
			const answers = await Promise.all(
				columnGroups(question).map((facets) =>
					counted(question, facets, abort.signal, (filters) => (this.most = filters))
				)
			);
			if (abort.signal.aborted) return;
			const read = answers.flat();
			this.#keep(key, {
				counts: Object.fromEntries(
					read.flatMap(({ facet, values }) => (values ? [[facet, values]] : []))
				),
				failed: read
					.filter((one) => one.values === null && one.refused === null)
					.map((one) => one.facet),
				refusal: read.find((one) => one.refused !== null)?.refused ?? null,
				unread: [...new Set(read.flatMap((one) => one.unread))],
				bells: now,
				takings,
				at: Date.now()
			});
		} finally {
			this.#abort = null;
			this.#asked = null;
			this.#asking = null;
			const next = this.#waiting;
			this.#waiting = null;
			if (next !== null) this.#ask(next);
		}
	}

	#keep(key: string, held: Held): void {
		this.#order = [...this.#order.filter((one) => one !== key), key];
		const next = { ...this.#held, [key]: held };
		while (this.#order.length > KEEP_AT_MOST) {
			const oldest = this.#order.shift();
			if (oldest !== undefined) delete next[oldest];
		}
		this.#held = next;
	}

	reset(): void {
		this.most = null;
		this.#held = {};
		this.#order = [];
		this.#abort?.abort();
		this.#abort = null;
		this.#asked = null;
		this.#asking = null;
		this.#waiting = null;
		this.#later = null;
		this.#stopWaiting();
	}
}

export const facetCounts = new FacetCountStore();

interface AskedAhead {
	query: Query;
	within?: Query;
}

export function countsAhead(asked: () => AskedAhead | null): void {
	let settled = $state(false);
	let ahead: FacetQuestion | null = null;
	let askedOf = '';
	let takings = libraryChanges.takings;
	$effect(() => {
		void screenBar.tools.subject;
		settled = false;
		const waited = setTimeout(() => (settled = true), 1000);
		return () => clearTimeout(waited);
	});
	$effect(() => {
		const tools = screenBar.tools;
		const now = asked();
		ahead = null;
		if (now === null || !ableTo(tools.filterable)) return;
		if (tools.count === undefined && !settled) return;
		const noun = tools.subject ?? 'asset';
		const facets = rememberedColumns(noun, tools.fixed).filter((one) => !isASpan(noun, one));
		ahead = { noun, facets, query: now.query, within: now.within };
		const key = keyOf(ahead);
		if (key === askedOf) return;
		askedOf = key;
		facetCounts.ask(ahead);
	});
	$effect(() => {
		void libraryChanges.generation;
		if (libraryChanges.takings === takings) return;
		takings = libraryChanges.takings;
		if (ahead !== null) facetCounts.ask(ahead);
	});
}
