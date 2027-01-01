import { api, type ApiPath } from '$lib/api/client';
import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
import type { components } from '$lib/api/schema';
import type { CheckState } from '$lib/components/common/Checkbox.svelte';
import { SAME_MUSIC_FIELD } from '$lib/player/music';
import { LIKE_FIELD, fileNameOf } from '$lib/search/like';
import { partsOf, sameFilters, taken, written, type Named } from '$lib/search/query-parts';
import { parameterValue } from '$lib/search/quoting';
import { goneLabel, type SavedSearch } from '$lib/search/saved-searches.svelte';
import type { ParsedClause } from '$lib/search/search.svelte';
import {
	asSent,
	bothNarrowings,
	FILING_PARAMETERS,
	facetNameKnown,
	facetNames,
	filingField,
	filingLabel,
	picksAreRepeated,
	readFiling,
	rememberFacetNames,
	wordsAreANamePrefix,
	type FilingParameter,
	type Subject
} from './facet-labels';
import type { Narrowing } from './screen-bar.svelte';
import { OWN, ownFilter } from './filter-limit';
import { WORDS } from './wall-words';

export function latest(where: Narrowing): URLSearchParams {
	return (where.written ?? where.read)();
}

export function addressNarrowing(
	at: () => Pick<URL, 'pathname' | 'search'>,
	go: (to: string) => unknown
): Narrowing {
	let onItsWay = $state.raw<URLSearchParams | null>(null);
	return {
		read: () => new URLSearchParams(at().search),
		written: () => new URLSearchParams(onItsWay ?? at().search),
		write: (next) => {
			next.delete('offset');
			onItsWay = next;
			const landed = () => {
				if (onItsWay === next) onItsWay = null;
			};
			void Promise.resolve(go(`${at().pathname}?${next}`)).then(landed, landed);
		}
	};
}

export function asQuery(params: URLSearchParams): Record<string, string | string[]> {
	const out: Record<string, string | string[]> = {};
	for (const name of new Set(params.keys())) {
		const held = params.getAll(name);
		out[name] = held.length === 1 ? held[0] : held;
	}
	return out;
}

export function withItsOwn(
	chosen: Record<string, string | string[]>,
	its: Record<string, string>
): string {
	const both = { ...bothNarrowings(chosen, its), ...ownFilter(its, chosen) };
	return new URLSearchParams(
		Object.entries(both).flatMap(([name, held]) => [held].flat().map((one) => [name, one]))
	).toString();
}

export function asCounted(
	subject: Subject,
	held: Record<string, string | string[]>
): Record<string, string | string[]> {
	if (!wordsAreANamePrefix(subject)) return held;
	const { [WORDS]: words, ...asked } = held;
	const rest: typeof held = { ...asked };
	if (rest.rating !== undefined) rest.rating = asSent(subject, 'rating', [rest.rating].flat());
	const said = (Array.isArray(words) ? words[0] : words)?.trim() ?? '';
	return said ? { ...rest, prefix: said, anywhere: 'true' } : rest;
}

export function sides(
	facet: string,
	where: Narrowing,
	held: URLSearchParams = where.read()
): { included: Named; excluded: Named } {
	const included: Named = { excluded: false, all: false, values: [] };
	const excluded: Named = { excluded: true, all: false, values: [] };
	for (const raw of held.getAll(facet)) {
		const said = taken(raw);
		const into = said.excluded ? excluded : included;
		if (!said.excluded && said.all) into.all = true;
		for (const one of said.values) if (!into.values.includes(one)) into.values.push(one);
	}
	return { included, excluded };
}

export function stanceOf(
	facet: string,
	value: string,
	where: Narrowing,
	held: URLSearchParams = where.read()
): CheckState {
	const { included, excluded } = sides(facet, where, held);
	if (included.values.includes(value)) return 'on';
	if (excluded.values.includes(value)) return 'out';
	return 'off';
}

function cycle(now: CheckState): CheckState {
	return now === 'off' ? 'on' : 'off';
}

export function pick(
	subject: Subject,
	facet: string,
	value: string,
	next: CheckState | undefined,
	where: Narrowing
): void {
	const from = latest(where);
	const { included, excluded } = sides(facet, where, from);
	const going = next ?? cycle(stanceOf(facet, value, where, from));

	included.values = included.values.filter((one) => one !== value);
	excluded.values = excluded.values.filter((one) => one !== value);
	if (going === 'on') included.values.push(value);
	if (going === 'out') excluded.values.push(value);

	where.write(placed(from, facet, spelled(subject, included, excluded)));
}

interface PicksNow {
	subject: Subject;
	narrowing: Narrowing;
	path: string;
	full?: boolean;
}

export class PendingPicks {
	#held = $state<Record<string, CheckState>>({});
	#on = '';
	readonly #now: () => PicksNow;

	constructor(now: () => PicksNow) {
		this.#now = now;
		$effect(() => this.#settle());
	}

	stance(facet: string, value: string, where: Narrowing): CheckState {
		const held = where === this.#now().narrowing ? this.#held[`${facet}\n${value}`] : undefined;
		return held ?? stanceOf(facet, value, where);
	}

	pick(facet: string, value: string, next: CheckState | undefined, where: Narrowing): void {
		const going = next ?? cycle(stanceOf(facet, value, where, latest(where)));
		const now = this.#now();
		if (where === now.narrowing) {
			if (now.full && going !== 'off' && this.stance(facet, value, where) === 'off') return;
			this.#on = now.path;
			this.#held = { ...this.#held, [`${facet}\n${value}`]: going };
		}
		pick(now.subject, facet, value, going, where);
	}

	#settle(): void {
		const held = this.#held;
		const keys = Object.keys(held);
		if (keys.length === 0) return;
		const now = this.#now();
		if (now.path !== this.#on) {
			this.#held = {};
			return;
		}
		const read = now.narrowing.read();
		const where: Narrowing = { read: () => read, write: () => {} };
		const still = keys.filter((key) => {
			const [facet = '', value = ''] = key.split('\n');
			return stanceOf(facet, value, where) !== held[key];
		});
		if (still.length < keys.length) {
			this.#held = Object.fromEntries(still.map((key) => [key, held[key] as CheckState]));
		}
	}
}

function spelled(subject: Subject, included: Named, excluded: Named): string[] {
	if (picksAreRepeated(subject)) {
		const refused = excluded.values.map((one) => `-${parameterValue(one)}`);
		return [...included.values.map(parameterValue), ...refused];
	}
	return [included, excluded].filter((one) => one.values.length > 0).map(written);
}

export function placed(
	params: URLSearchParams,
	facet: string,
	values: readonly string[]
): URLSearchParams {
	const next = new URLSearchParams();
	let done = false;
	for (const [name, value] of params) {
		if (name !== facet) next.append(name, value);
		else if (!done) for (const one of values) next.append(facet, one);
		done ||= name === facet;
	}
	if (!done) for (const one of values) next.append(facet, one);
	return next;
}

export const PRESENCE_COLUMNS: readonly string[] = [
	'tags',
	'people',
	'sites',
	'collections',
	'photo_sets',
	'songs'
];

const PRESENCE: readonly string[] = [...PRESENCE_COLUMNS, 'loops'];

const OPPOSITE: Record<string, string> = { any: 'none', none: 'any' };

export function opposite(subject: Subject, facet: string, value: string): string | undefined {
	return (subject === 'asset' ? PRESENCE.includes(facet) : facet === 'tags')
		? OPPOSITE[value]
		: undefined;
}

export function flip(subject: Subject, facet: string, value: string, where: Narrowing): void {
	const other = opposite(subject, facet, value);
	if (other === undefined) {
		pick(subject, facet, value, stanceOf(facet, value, where) === 'out' ? 'on' : 'out', where);
		return;
	}
	const from = latest(where);
	const { included, excluded } = sides(facet, where, from);
	for (const held of [included, excluded]) {
		held.values = held.values.map((one) => (one === value ? other : one));
	}
	where.write(placed(from, facet, spelled(subject, included, excluded)));
}

export interface Placed<T> {
	field: string;
	value: string;
	key: string;
	from: T;
}

export class ChipOrder {
	private seen = new Map<string, string[]>();

	lay<T>(
		held: readonly T[],
		read: (one: T) => { field: string; values: readonly string[] },
		same: (field: string, value: string) => string = (_field, value) => value
	) {
		const byField = new Map<string, Omit<Placed<T>, 'key'>[]>();
		for (const one of held) {
			const { field, values } = read(one);
			const row = byField.get(field) ?? [];
			byField.set(field, row);
			for (const value of values) row.push({ field, value, from: one });
		}
		for (const field of [...this.seen.keys()]) if (!byField.has(field)) this.seen.delete(field);
		const out: Placed<T>[] = [];
		for (const [field, row] of byField) {
			const now = row.map((chip) => same(field, chip.value));
			const order = (this.seen.get(field) ?? []).filter((one) => now.includes(one));
			for (const one of now) if (!order.includes(one)) order.push(one);
			this.seen.set(field, order);
			const times = new Map<string, number>();
			const at = (chip: { value: string }) => order.indexOf(same(field, chip.value));
			const sorted = [...row].sort((a, b) => at(a) - at(b));
			for (const chip of sorted) {
				const slot = same(field, chip.value);
				const n = times.get(slot) ?? 0;
				times.set(slot, n + 1);
				out.push({ ...chip, key: `${field}=${slot}#${n}` });
			}
		}
		return out;
	}
}

const ASKED_WITH: readonly string[] = ['q', 'depth', 'meaning', OWN];
const ORDER: readonly string[] = ['sort', 'seed'];
const PLACE: readonly string[] = ['from', 'offset'];

export function keptOnThisScreen(
	screen: URLSearchParams,
	kept: URLSearchParams,
	keptNames: readonly string[]
): URLSearchParams {
	const question = new Set<string>([...keptNames, ...ASKED_WITH]);
	const keptOrder = ORDER.some((name) => kept.has(name));
	const next = new URLSearchParams();
	for (const [name, value] of screen) {
		if (question.has(name) || PLACE.includes(name)) continue;
		if (keptOrder && ORDER.includes(name)) continue;
		next.append(name, value);
	}
	for (const [name, value] of kept) {
		if (question.has(name) || ORDER.includes(name)) next.append(name, value);
	}
	return next;
}

export function keptOnNow(
	kept: readonly SavedSearch[],
	screen: URLSearchParams,
	reads: { names: readonly string[]; words: readonly string[]; wall: string | null }
): SavedSearch | null {
	const wordsIn = (asked: URLSearchParams) =>
		reads.words.map((name) => (asked.get(name) ?? '').trim());
	const here = partsOf(screen.toString(), reads.names);
	const words = wordsIn(screen);
	if (here.length === 0 && words.every((one) => one === '')) return null;
	const same = kept.filter(
		(one) =>
			sameFilters(partsOf(one.query, reads.names), here) &&
			wordsIn(new URLSearchParams(one.query)).every((said, at) => said === words[at])
	);
	return (
		same.find((one) => reads.wall !== null && one.opens_wall === reads.wall) ?? same[0] ?? null
	);
}

const AN_ID = /^[0-9A-HJKMNP-TV-Z]{26}$/;

const FILE_FIELDS: readonly string[] = [LIKE_FIELD, SAME_MUSIC_FIELD];

const PERSON_FIELDS: readonly string[] = ['unnamed_face'];

const FILE_WALL_READS: Record<string, string> = {
	people: '/people/',
	tags: '/tags/',
	sites: '/sites/',
	collections: '/collections/',
	photo_sets: '/photo-sets/',
	songs: '/songs/'
};

type NamedThing =
	| components['schemas']['PersonView']
	| components['schemas']['TagView']
	| components['schemas']['SiteView']
	| components['schemas']['CollectionSummary']
	| components['schemas']['PhotoSetSummary']
	| components['schemas']['SongSummary'];

const GONE_AS: Record<'site' | 'tag', string> = { site: 'sites', tag: 'tags' };

function filingPage(parameter: FilingParameter, id: string): ApiPath {
	const at = encodeURIComponent(id);
	if (parameter === 'filed') return `/sites/${at}`;
	if (parameter === 'tagged') return `/tags/${at}`;
	return `/people/${at}`;
}

type FilingThing =
	| components['schemas']['SiteView']
	| components['schemas']['TagView']
	| components['schemas']['PersonView'];

interface ChipSources {
	subject(): Subject;
	describing(): Narrowing;
	named(): [string, string][];
	clauses(): ParsedClause[];
}

export class ChipNames {
	private from: ChipSources;
	folders = $state<Record<string, string | null>>({});
	private filingNames = $state<Record<string, string | null>>({});
	private asked = new Set<string>();

	readonly filings = $derived.by(() => {
		if (this.from.subject() !== 'asset') return [];
		const held = this.from.describing().read();
		return FILING_PARAMETERS.flatMap((parameter) =>
			held
				.getAll(parameter)
				.filter((value) => value.trim() !== '')
				.map((value) => ({ parameter, value, filing: readFiling(parameter, value) }))
		);
	});

	readonly filingChips = $derived(
		this.filings.map(({ parameter, value, filing }) => {
			const key = filing ? `${parameter} ${filing.subject}` : '';
			const name = filing ? (this.filingNames[key] ?? null) : null;
			return {
				parameter,
				value,
				shown: filingField(parameter),
				label: filing ? filingLabel(filing, name) : value,
				href: filing && name !== null ? filingPage(parameter, filing.subject) : undefined
			};
		})
	);

	private round = $state(0);

	constructor(from: ChipSources) {
		this.from = from;
		whenChanged(libraryChanges, () => {
			this.asked.clear();
			this.round += 1;
		});
		$effect(() => this.askFolders());
		$effect(() => this.askFacetNames());
		$effect(() => this.askFileNames());
		$effect(() => this.askPersonNames());
		$effect(() => this.askFilings());
	}

	private first(key: string): boolean {
		void this.round;
		if (this.asked.has(key)) return false;
		this.asked.add(key);
		return true;
	}

	private askFolders(): void {
		for (const value of this.from.describing().read().getAll('in')) {
			for (const one of taken(value).values) {
				if (!AN_ID.test(one) || !this.first(`folder ${one}`)) continue;
				api
					.get<components['schemas']['FolderDetail']>(`/library/folders/${encodeURIComponent(one)}`)
					.then((found) => (this.folders = { ...this.folders, [one]: found.name || null }))
					.catch(() => (this.folders = { ...this.folders, [one]: null }));
			}
		}
	}

	private askFacetNames(): void {
		const subject = this.from.subject();
		for (const [name, value] of this.from.named()) {
			const kind = facetNames(subject, name);
			const read =
				subject === 'asset'
					? FILE_WALL_READS[name]
					: kind && (kind === 'site' ? '/sites/' : '/tags/');
			if (!read) continue;
			const field = kind ? GONE_AS[kind] : name;
			for (const one of taken(value).values) {
				if (!AN_ID.test(one) || facetNameKnown(name, one)) continue;
				if (!this.first(`${read} ${name} ${one}`)) continue;
				api
					.get<Pick<NamedThing, 'name'>>(`${read}${encodeURIComponent(one)}` as ApiPath)
					.then((found) => rememberFacetNames(name, [{ value: one, count: 0, label: found.name }]))
					.catch((error: { status?: number } | undefined) => {
						if (error?.status === 404)
							rememberFacetNames(name, [{ value: one, count: 0, label: goneLabel(field, one) }]);
					});
			}
		}
	}

	private askFileNames(): void {
		for (const [name, one] of this.idsOf(FILE_FIELDS)) {
			if (!AN_ID.test(one) || facetNameKnown(name, one)) continue;
			if (!this.first(`file ${name} ${one}`)) continue;
			api
				.get<components['schemas']['AssetDetail']>(`/assets/${encodeURIComponent(one)}` as ApiPath)
				.then((found) => {
					const said = fileNameOf(found);
					if (said) rememberFacetNames(name, [{ value: one, count: 0, label: said }]);
				})
				.catch(() => undefined);
		}
	}

	private askPersonNames(): void {
		for (const [name, one] of this.idsOf(PERSON_FIELDS)) {
			if (!AN_ID.test(one) || facetNameKnown(name, one)) continue;
			if (!this.first(`person ${name} ${one}`)) continue;
			api
				.get<components['schemas']['PersonView']>(`/people/${encodeURIComponent(one)}` as ApiPath)
				.then((found) => rememberFacetNames(name, [{ value: one, count: 0, label: found.name }]))
				.catch(() => undefined);
		}
	}

	private idsOf(fields: readonly string[]): [string, string][] {
		return [
			...this.from
				.named()
				.filter(([name]) => fields.includes(name))
				.flatMap(([name, value]) =>
					taken(value).values.map((one): [string, string] => [name, one])
				),
			...this.from
				.clauses()
				.flatMap((clause) =>
					clause.field !== null && fields.includes(clause.field)
						? clause.values.map((one): [string, string] => [clause.field as string, one])
						: []
				)
		];
	}

	private askFilings(): void {
		for (const { parameter, filing } of this.filings) {
			if (!filing) continue;
			const key = `${parameter} ${filing.subject}`;
			if (!this.first(`filing ${key}`)) continue;
			api
				.get<FilingThing>(filingPage(parameter, filing.subject))
				.then((found) => (this.filingNames = { ...this.filingNames, [key]: found.name }))
				.catch(() => (this.filingNames = { ...this.filingNames, [key]: null }));
		}
	}

	folderSaid(value: string): string {
		if (!AN_ID.test(value)) return value;
		return this.folders[value] ?? 'a folder';
	}
}
