/*
 * THE FACET PANEL'S COUNTS, held ready before the panel opens.
 *
 * Asked when a filterable screen has drawn its first page, and while the panel is open again
 * whenever the live feed says the library moved. A panel opened on older numbers draws them until
 * the new ones land, so "Counting..." is only for a question never asked on this tab. One batch in flight and one waiting, the
 * newest question, so a toggle asks each column once; the batch out is stopped when the newest
 * question asks the same columns over another set.
 */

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

/** One question the panel asks: which noun, which columns, and the set they are counted over. */
export interface FacetQuestion {
	noun: Subject;
	facets: readonly string[];
	query: Query;
	within?: Query;
}

/** Five columns at a time; five, not six, so a name still fits a column on a 1280 screen. */
export const COLUMNS = 5;

/** The most values a column holds, the server's cap: at this many there may be more. */
const MOST_VALUES = 200;

/** Where the columns each noun shows are remembered between visits. */
const COLUMNS_KEY = 'sift.filters.columns';

export function columnsKey(noun: Subject): string {
	return `${COLUMNS_KEY}.${noun}`;
}

/** The dimensions this account may ask about for a noun, less the ones the wall already is. */
export function offeredFacets(noun: Subject, fixed: readonly string[] = []) {
	return facetsFor(noun).filter(
		(one) => (!one.admin || session.isAdmin) && !fixed.includes(one.key)
	);
}

/** Whether a dimension is a span the panel draws itself rather than a set the server counts. */
export function isASpan(noun: Subject, key: string): boolean {
	return facetsFor(noun).some((one) => one.key === key && one.span === true);
}

/*
 * A note under the file wall's older key is moved to its own key rather than dropped: from
 * `remembered`, so a browser that never opens this is never written, and with no "done" flag.
 */
function movedToTheFileWall(): void {
	const old = readStored(COLUMNS_KEY);
	if (old === null) return;
	if (readStored(columnsKey('asset')) === null) writeStored(columnsKey('asset'), old);
	clearStored(COLUMNS_KEY);
}

/**
 * The five columns a noun opens on, as remembered: validated on the way back in (a dropped or
 * admin-only dimension, duplicates) and topped up from the ordinary order.
 */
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

/** One column's own question: the screen's, less the column's own pick, within the target's. */
export function columnQuery(question: FacetQuestion, facet: string): Query {
	const { [facet]: _mine, ...rest } = question.query;
	const out: Query = { ...rest };
	for (const [name, value] of Object.entries(question.within ?? {})) {
		const held = [...new Set([out[name] ?? [], value].flat())];
		out[name] = held.length === 1 ? held[0] : held;
	}
	return out;
}

/** A query's parameters in name order, so the same filters in another order are one question. */
function inNameOrder(query: Query): [string, string | string[]][] {
	return Object.entries(query).sort(([name], [other]) => name.localeCompare(other));
}

/** The question as a key. */
function keyOf(question: FacetQuestion): string {
	const asked = [question.query, question.within ?? {}].map(inNameOrder);
	return JSON.stringify([vault.generation, question.noun, question.facets, asked]);
}

/** The most columns one request to `/assets/facets/columns` may name. */
const COLUMNS_PER_REQUEST = 16;

/**
 * The columns asked together: on a wall of files, those whose own question is the same go in one
 * request; any other noun asks one column at a time.
 */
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

/** One column's answer: its values, null where it was not read, and the server's sentence where the
 *  search it was asked over was refused whole. */
interface Column {
	facet: string;
	values: FacetValue[] | null;
	refused: string | null;
	/** Each filter of that search whose value could not be read, in a sentence. */
	unread: string[];
}

/**
 * One group's columns, by the name each was asked under: an alias (`folder`) is answered under the
 * name it stands for (`in`), so a column the answer names that nobody asked for is the alias's.
 * A group that could not be read answers null for each of its columns; the other groups still hold.
 */
async function counted(
	question: FacetQuestion,
	facets: string[],
	signal: AbortSignal,
	most: (filters: number) => void
): Promise<Column[]> {
	/** The files' columns, which also say the most filters a search takes. */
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
			/* The names beside the ids, kept for the chips, which hold only the id. */
			rememberFacetNames(facet, values);
			return { facet, values, refused, unread: unreadIn(answered?.problems).map(unreadSays) };
		});
	} catch {
		return facets.map((facet) => ({ facet, values: null, refused: null, unread: [] }));
	}
}

/**
 * The columns whose box asks the server, which searches every value rather than the 200 held: the
 * named ones, whose values have no bound. A column of a few fixed values filters what it holds.
 */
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

/** The same on the other walls: each wall's named columns, which its own route searches. */
const SEARCHED_ON_A_WALL: Partial<Record<Subject, readonly string[]>> = {
	person: ['tags', 'country'],
	site: ['parent', 'tags'],
	tag: ['parent'],
	collection: ['tags'],
	photo_set: ['tags'],
	song: ['artists']
};

/**
 * The columns whose values are codes this client names (a country): the server cannot match the
 * name shown, so it is sent the codes whose names were typed.
 */
const CODED: Partial<Record<Subject, Record<string, (text: string) => string[]>>> = {
	asset: { nationality: countriesMatching },
	person: { country: countriesMatching }
};

/** Whether a column's box asks the server, which takes `match` for that wall's named columns. */
export function searchedOnTheServer(noun: Subject, facet: string): boolean {
	const searched = noun === 'asset' ? SEARCHED_ON_THE_SERVER : SEARCHED_ON_A_WALL[noun];
	return searched?.includes(facet) ?? false;
}

/**
 * The values of one column whose name holds `text`, over every value the viewer may see, each
 * counted as choosing it filters: a folder with everything below it, a name with its files.
 */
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

/** The same columns over another set: the answer on its way to the older one is no use. */
function supersedes(older: FacetQuestion, newer: FacetQuestion): boolean {
	return (
		older.noun === newer.noun &&
		older.facets.length === newer.facets.length &&
		older.facets.every((facet, at) => newer.facets[at] === facet) &&
		keyOf(older) !== keyOf(newer)
	);
}

/** Where the live feed stands: an answer older than this is drawn while it is asked again. */
function bells(): string {
	return `${libraryChanges.generation}|${arrivals.generation}`;
}

interface Held {
	counts: Record<string, FacetValue[]>;
	/** The columns whose read failed: not empty ones, and in `counts` under no name. */
	failed: readonly string[];
	/** The server's sentence where a column's search was refused whole: asking again changes nothing. */
	refusal: string | null;
	/** The filters whose value could not be read, a sentence each. */
	unread: readonly string[];
	bells: string;
	/** The takings told of when it was asked: one since, and the window is a second. */
	takings: number;
	/** When the answer landed (`Date.now`), so the bells of an import re-ask it at a walking pace. */
	at: number;
}

/* How soon a question answered may be asked again for a bell: every screen's walking pace. Each
 * column is a count over the whole library, so the bells within the window ask once, at its end. */
export { RE_ASKED_EVERY_MS };

/** How many questions are kept, oldest out first: a tab's walls and their recent filters. */
const KEEP_AT_MOST = 24;

export class FacetCountStore {
	/** The most filters a search of files takes, once a column has been answered. */
	most = $state<number | null>(null);
	#held = $state<Record<string, Held>>({});
	#order: string[] = [];
	/** The question being asked now, as key and bells, and the newest one waiting behind it. */
	#asking: string | null = null;
	#waiting: FacetQuestion | null = null;
	/** The newest question a bell asked too soon, and the timer that asks it at the window's end. */
	#later: FacetQuestion | null = null;
	#timer: ReturnType<typeof setTimeout> | null = null;
	/** The batch on its way and the question it answers, so a newer one can stop it. */
	#abort: AbortController | null = null;
	#asked: FacetQuestion | null = null;

	/** The counts held for this question, current or about to be replaced; none if never asked. */
	answerTo(question: FacetQuestion): Record<string, FacetValue[]> | undefined {
		return this.#held[keyOf(question)]?.counts;
	}

	/** The columns of this question whose read failed, which the panel says. */
	failedOf(question: FacetQuestion): readonly string[] {
		return this.#held[keyOf(question)]?.failed ?? [];
	}

	/** The server's sentence where it refused to count over this search, or null. */
	refusalOf(question: FacetQuestion): string | null {
		return this.#held[keyOf(question)]?.refusal ?? null;
	}

	/** A sentence for each filter of this question whose value could not be read. */
	unreadOf(question: FacetQuestion): readonly string[] {
		return this.#held[keyOf(question)]?.unread ?? [];
	}

	/** Ask, unless the answer held is current and whole or the same question is already out. */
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
			/* A batch stopped for a newer question is nobody's answer, not a row of empty columns. */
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

	/** Forget everything: a test's clean slate. */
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

/** What the bar asks ahead: the set the columns are counted over. */
interface AskedAhead {
	query: Query;
	within?: Query;
}

/**
 * Ask the counts for the columns the panel would open on, on a screen with filters, once it has
 * drawn its first page (or a second has passed). Called from setup. A bell is the open panel's to
 * ask for: each column is a count over the whole library, and a closed one draws none of them. Only
 * something taken from this account is asked for here too, so what is held never names it for long.
 */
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
		// The wall's own re-reads run this again with the same question.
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
