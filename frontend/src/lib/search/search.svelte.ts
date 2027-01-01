import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import type { ReadonlyURLSearchParams } from '$app/state';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { quoted, valuesIn } from '$lib/search/quoting';
import { FIRST_FEW, stepFrom } from '$lib/components/common/first-few';
import { nextStep } from '$lib/components/common/show-more.svelte';

export { quoted };

/* LIVE: nothing moves it (suggestions for what is being typed, asked again on every keystroke) */

export type Suggestion = components['schemas']['SuggestionOut'];

export type Remembered = components['schemas']['RecentOut'];

export const QUERY_KIND = 'query';

type FilterHelp = components['schemas']['FilterOut'];

export type Suggestions = components['schemas']['Suggestions'];

export type ParsedClause = components['schemas']['ParsedClause'];

export type ParsedQuery = components['schemas']['ParsedQuery'];

export async function parseQuery(query: string): Promise<ParsedQuery> {
	if (!query.trim()) return { text: '', clauses: [], terms: {}, problems: [], filters: 0 };
	try {
		return await api.get<ParsedQuery>('/search/parse', { query: { q: query } });
	} catch {
		return { text: query, clauses: [], terms: {}, problems: [], filters: 0 };
	}
}

export async function suggestionsFor(field: string, prefix: string): Promise<Suggestion[]> {
	const wanted = prefix.trim();
	if (!wanted) return [];
	const answer = await api.get<Suggestions>('/search/suggest', {
		query: { field, prefix: wanted }
	});
	return answer.matches;
}

const DEBOUNCE_MS = 120;

export const SHORTEST_WORD = 3;

export function worthAsking(text: string): boolean {
	if (text === '' || /\s$/.test(text)) return true;
	const word = text.split(/\s+/).pop() ?? '';
	const letters = [...word.replace(/^[-"']+/, '')].length;
	return letters === 0 || letters >= (phoneWidth.yes ? 1 : SHORTEST_WORD);
}

export type Row =
	| { kind: 'filter'; filter: FilterHelp }
	| { kind: 'match'; match: Suggestion }
	| { kind: 'recent'; remembered: Remembered }
	| { kind: 'text'; query: string }
	| { kind: 'more'; group: Group; reveals: number };

export type Group = 'match' | 'filter' | 'recent';

const EMPTY: Suggestions = {
	token: null,
	filters: [],
	matches: [],
	recent: [],
	replace_from: null,
	matched_from: null,
	for_query: ''
};

export class SearchBox {
	#suggestions = $state<Suggestions>(EMPTY);
	#shown = $state<Record<Group, number>>({
		match: FIRST_FEW,
		filter: FIRST_FEW,
		recent: FIRST_FEW
	});

	get suggestions(): Suggestions {
		return this.#suggestions;
	}

	set suggestions(next: Suggestions) {
		this.#suggestions = next;
		this.#shown = { match: FIRST_FEW, filter: FIRST_FEW, recent: FIRST_FEW };
	}
	highlighted = $state(-1);
	open = $state(false);

	owner = $state<symbol | null>(null);

	sheetOpen = $state(false);

	sheetWanted = $state(0);

	askForSheet(): void {
		this.sheetWanted += 1;
	}

	switching = $state(false);

	claim(who: symbol): void {
		this.owner = who;
	}

	release(who: symbol): void {
		if (this.owner === who) this.owner = null;
	}

	ownedBy(who: symbol): boolean {
		return this.owner === null || this.owner === who;
	}

	#generation = 0;
	#timer: ReturnType<typeof setTimeout> | null = null;
	#abort: AbortController | null = null;

	suggest(query: string): void {
		if (this.#timer) clearTimeout(this.#timer);
		this.#timer = null;
		this.#abort?.abort();
		this.#abort = null;
		this.#generation += 1;
		if (!worthAsking(query)) {
			this.#settle({ ...EMPTY, for_query: query });
			return;
		}
		this.#timer = setTimeout(() => void this.#fetch(query), DEBOUNCE_MS);
	}

	#settle(next: Suggestions): void {
		this.suggestions = next;
		this.#generation += 1;
		if (this.highlighted >= this.rows.length) this.highlighted = -1;
	}

	async #fetch(query: string): Promise<void> {
		this.#timer = null;
		const generation = ++this.#generation;
		const abort = new AbortController();
		this.#abort = abort;
		try {
			const answer = await api.get<Suggestions>('/search/suggest', {
				query: { q: query },
				signal: abort.signal
			});
			if (generation !== this.#generation) return;
			this.suggestions = answer;
			this.highlighted = -1;
		} catch {
			if (generation !== this.#generation) return;
			this.suggestions = { ...EMPTY, for_query: query };
		} finally {
			if (this.#abort === abort) this.#abort = null;
		}
	}

	describes(query: string): boolean {
		return this.suggestions.for_query === query;
	}

	teardown(): void {
		if (this.#timer) clearTimeout(this.#timer);
		this.#timer = null;
		this.#abort?.abort();
		this.#generation += 1;
	}

	get rows(): Row[] {
		const { filters, matches, recent } = this.suggestions;
		return [
			...this.#textRow(),
			...this.#band(
				matches.map((match): Row => ({ kind: 'match', match })),
				'match'
			),
			...this.#band(
				filters.map((filter): Row => ({ kind: 'filter', filter })),
				'filter'
			),
			...this.#band(
				recent.map((remembered): Row => ({ kind: 'recent', remembered })),
				'recent'
			)
		];
	}

	#band(rows: Row[], group: Group): Row[] {
		const shown = this.#shown[group];
		if (rows.length <= shown) return rows;
		return [
			...rows.slice(0, shown),
			{ kind: 'more', group, reveals: nextStep({ shown, total: rows.length }) }
		];
	}

	showMore(group: Group): void {
		const shown = this.#shown[group];
		this.#shown = { ...this.#shown, [group]: shown + stepFrom(shown) };
	}

	#textRow(): Row[] {
		const query = this.suggestions.for_query.trim();
		if (!query) return [];
		if (this.suggestions.token !== null) return [];
		if (this.suggestions.matches.length === 0 && !phoneWidth.yes) return [];
		return [{ kind: 'text', query }];
	}

	move(delta: number): void {
		const slots = this.rows.length + 1;
		if (slots === 1) return;
		const at = this.highlighted + 1;
		this.highlighted = ((((at + delta) % slots) + slots) % slots) - 1;
	}

	dismiss(): void {
		this.open = false;
		this.highlighted = -1;
	}

	async remember(query: string): Promise<void> {
		const cleaned = query.trim();
		if (!cleaned) return;
		await this.#keep({ kind: 'query', subject: cleaned, label: cleaned });
	}

	async rememberPick(remembered: Remembered): Promise<void> {
		if (!remembered.subject || !remembered.label) return;
		await this.#keep(remembered);
	}

	async #keep(remembered: Remembered): Promise<void> {
		try {
			await api.post('/search/history', { body: remembered });
		} catch {}
	}

	async clearHistory(): Promise<void> {
		await api.del('/search/history');
		this.#settle({ ...this.suggestions, recent: [] });
	}

	async forgetRecent(remembered: Remembered): Promise<void> {
		await api.del('/search/history', { query: { q: remembered.subject } });
		this.#settle({
			...this.suggestions,
			recent: this.suggestions.recent.filter((one) => one.subject !== remembered.subject)
		});
	}
}

type AddressRead = 'ignore' | 'record' | 'follow';

export function readAddress(asked: string, followed: string | null, whole: string): AddressRead {
	if (asked === followed) return 'ignore';
	if (asked === whole.trim()) return 'record';
	return 'follow';
}

export function addressQuery(params: ReadonlyURLSearchParams, screenHasItsOwnBox: boolean): string {
	if (screenHasItsOwnBox) return '';
	return params.get('q') ?? '';
}

export function applySuggestion(
	typed: string,
	value: string,
	token: string,
	replaceFrom: number
): string {
	if (replaceFrom < 0 || replaceFrom > typed.length) return typed;
	return `${typed.slice(0, replaceFrom)}${token}:${quoted(value)} `;
}

export function applyFilter(typed: string, field: string, replaceFrom: number): string {
	if (replaceFrom < 0 || replaceFrom > typed.length) return typed;
	return `${typed.slice(0, replaceFrom)}${field}:`;
}

export function dropToken(typed: string, replaceFrom: number): string {
	if (replaceFrom < 0 || replaceFrom > typed.length) return typed;
	return typed.slice(0, replaceFrom);
}

export const FIELDS = [
	'tags',
	'people',
	'sites',
	'collections',
	'photo_sets',
	'songs',
	'loops',
	'in',
	'media',
	'filetype',
	'rating',
	'o_count',
	'fav',
	'sharing',
	'added',
	'duration',
	'resolution',
	'size',
	'vcodec',
	'acodec',
	'filename',
	'title',
	'music',
	'viewed',
	'orientation',
	'enriched',
	'enrichment',
	'created',
	'released',
	'network',
	'gender',
	'hair',
	'eyes',
	'ethnicity',
	'nationality',
	'breasts',
	'height',
	'age',
	'career',
	'usernames',
	'artists',
	'pmv',
	'same_music',
	'like',
	'left_out',
	'unnamed_face',
	'platforms',
	'type',
	'folder',
	'file_type',
	'media_type',
	'favorites',
	'sharing_status',
	'failed',
	'file_size',
	'video_codec',
	'audio_codec',
	'file_name',
	'name',
	'enriched_by',
	'created_by',
	'asked_a_stash-box',
	'hair_colour',
	'eye_colour',
	'breast_type',
	'hair_color',
	'eye_color',
	'country',
	'height_cm',
	'career_start_year',
	'pmv_creator',
	'career_start',
	'artist',
	'release_date',
	'view_status',
	'similar_to_this',
	'song',
	'face_still_unnamed'
] as const;

export function savedQuery(stored: string): string {
	const params = new URLSearchParams(stored);
	const typed = params.get('q');
	const parts = typed ? [typed] : [];
	for (const name of FIELDS) {
		for (const value of params.getAll(name)) {
			const refused = value.startsWith('-') && value.length > 1;
			const { values, any } = valuesIn(refused ? value.slice(1) : value);
			if (values.length === 0) continue;
			const joined = values.map(quoted).join(any ? '|' : ',');
			parts.push(`${refused ? '-' : ''}${name}:${joined}`);
		}
	}
	return parts.join(' ');
}

export function storedQuery(query: string): string {
	return new URLSearchParams({ q: query }).toString();
}

export interface Rule {
	field: string;
	how: string;
	values: string;
}

export function ruleText(rule: Rule): string {
	if (rule.how === 'empty') return `-${rule.field}`;
	if (rule.how === 'present') return `${rule.field}:any`;

	const values = rule.values
		.split(',')
		.map((value) => value.trim())
		.filter(Boolean);
	if (values.length === 0) return '';

	if (rule.how === 'none') {
		return values.map((value) => `-${rule.field}:${quoted(value)}`).join(' ');
	}
	if (rule.how === 'all') return `${rule.field}:${values.map(quoted).join(',')}`;
	return values.map((value) => `${rule.field}:${quoted(value)}`).join(' OR ');
}

export function rowFor(clause: ParsedClause): Rule | null {
	if (clause.field == null) return null;
	const rule: Rule =
		clause.present !== null
			? { field: clause.field, how: clause.present ? 'present' : 'empty', values: '' }
			: {
					field: clause.field,
					how: clause.negated ? 'none' : clause.match,
					values: clause.values.join(', ')
				};
	return ruleText(rule) === clause.query ? rule : null;
}

export function singleFor(clause: ParsedClause): string | null {
	if (clause.field === null) return null;
	if (clause.present !== null) {
		const word = clause.present ? 'any' : 'none';
		return `${clause.field}:${word}` === clause.query ? word : null;
	}
	if (clause.negated || clause.values.length !== 1) return null;
	const value = clause.values[0];
	return `${clause.field}:${quoted(value)}` === clause.query ? value : null;
}

export interface Chip {
	field: string;
	value: string;
	query?: string;
	simple?: boolean;
}

export function chipText(chip: Chip): string {
	return chip.query ?? `${chip.field}:${quoted(chip.value)}`;
}

export function chipValueText(chip: Chip): string {
	return quoted(chip.value);
}

export function serialise(chips: Chip[], text: string): string {
	const front = chips.map(chipText).join(' ');
	if (!front) return text;
	return text ? `${front} ${text}` : `${front} `;
}

export function chipPrefixLength(chips: Chip[]): number {
	const front = chips.map(chipText).join(' ');
	return front ? front.length + 1 : 0;
}

export function sameChip(one: Chip, other: Chip): boolean {
	return chipText(one) === chipText(other);
}

export function chipsFromParsed(parsed: ParsedQuery): { chips: Chip[]; text: string } {
	const chips = parsed.clauses.map((clause) => ({
		field: clause.field ?? '',
		value: chipLabel(clause),
		query: clause.query,
		simple:
			clause.field !== null &&
			clause.values.length === 1 &&
			!clause.negated &&
			clause.present === null
	}));
	return { chips, text: parsed.text };
}

export function chipLabel(clause: ParsedClause): string {
	if (clause.present !== null) return clause.present ? 'any' : 'none';
	return valuesLabel(clause.values, {
		all: clause.match !== 'any',
		excluded: clause.negated
	});
}

export function valuesLabel(
	values: string[],
	{ all = false, excluded = false }: { all?: boolean; excluded?: boolean } = {}
): string {
	const joined = values.join(excluded || !all ? ' or ' : ' and ');
	return excluded ? `not ${joined}` : joined;
}

export const searchBox = new SearchBox();
