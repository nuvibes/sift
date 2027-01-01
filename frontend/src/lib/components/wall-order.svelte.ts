import { goto } from '$app/navigation';
import { page as address } from '$app/state';
import { bothNarrowings } from '$lib/components/shell/facet-labels';
import { OWN, ownFilter } from '$lib/components/shell/filter-limit';
import type { RowSource } from '$lib/grid/grid.svelte';
import {
	DEFAULT_SORT,
	FAVORITED_ORDERS,
	gridSort,
	mintSeed,
	RANDOM,
	RELEVANCE,
	RELEVANCE_BY_MEANING,
	RESHUFFLE,
	RESHUFFLE_OPTION,
	SIMILARITY,
	similarityChoice,
	similarToQuery,
	SORT_OPTIONS,
	WALL_ONLY_ORDERS,
	type SimilarTo
} from '$lib/grid/sort-state.svelte';
import { FIELDS } from '$lib/search/search.svelte';

const OPINION_FILTERS = ['fav', 'rating', 'o_count'];
const OPINION_SORTS: ReadonlySet<string> = new Set([
	'favorite',
	'rating',
	'viewed',
	'most_viewed',
	'o_count',
	...FAVORITED_ORDERS
]);

const FILTER_PARAMS: ReadonlySet<string> = new Set<string>(['q', OWN, ...FIELDS]);

function firstOf(value: string | string[] | undefined): string | undefined {
	return Array.isArray(value) ? value[0] : value;
}

interface WallFacts {
	query(): Record<string, string>;
	source(): RowSource;
	fixedSort(): string | undefined;
	pinnable(): boolean;
}

export class WallOrder {
	private wall: WallFacts;

	constructor(wall: WallFacts) {
		this.wall = wall;
	}

	readonly fromAddress = $derived.by<Record<string, string | string[]>>(() =>
		this.wall.source().filterable !== true
			? {}
			: Object.fromEntries(
					[...new Set(address.url.searchParams.keys())]
						.filter((name) => FILTER_PARAMS.has(name))
						.map((name) => {
							const held = address.url.searchParams.getAll(name);
							return [name, held.length === 1 ? (held[0] as string) : held];
						})
				)
	);

	readonly askedSort = $derived.by(() => address.url.searchParams.get('sort'));

	readonly byMeaning = $derived.by(
		() => address.url.searchParams.get('meaning') === '1' || this.askedSort === RELEVANCE_BY_MEANING
	);

	private readonly searching = $derived.by(() =>
		Boolean((firstOf(this.fromAddress.q) ?? this.wall.query().q ?? '').trim())
	);

	private readonly liking = $derived.by(
		() =>
			Boolean(
				firstOf(this.fromAddress.like) ??
				firstOf(this.fromAddress.similar_to_this) ??
				this.wall.query().like
			) || /(^|\s)\(*like:\S/i.test(firstOf(this.fromAddress.q) ?? this.wall.query().q ?? '')
	);

	readonly similarTo = $derived.by<SimilarTo>(() =>
		this.byMeaning &&
		similarToQuery(firstOf(this.fromAddress.q) ?? this.wall.query().q ?? '') === 'words'
			? 'words'
			: this.liking
				? 'file'
				: null
	);

	private readonly wordsMatched = $derived.by(
		() =>
			this.searching &&
			!this.byMeaning &&
			similarToQuery(firstOf(this.fromAddress.q) ?? this.wall.query().q ?? '') === 'words'
	);

	private readonly wallDefault = $derived.by(() =>
		this.similarTo ? SIMILARITY : this.wordsMatched ? RELEVANCE : DEFAULT_SORT
	);

	readonly order = $derived.by(
		() => this.askedSort ?? (gridSort.value === DEFAULT_SORT ? this.wallDefault : gridSort.value)
	);

	private readonly askedSeed = $derived.by(() => address.url.searchParams.get('seed'));

	offers(key: string): boolean {
		const source = this.wall.source();
		if (source.drops?.includes(key)) return false;
		if (source.sorts !== null) return source.sorts.includes(key);
		return !WALL_ONLY_ORDERS.has(key) || (source.adds ?? []).includes(key);
	}

	readonly sortOptions = $derived.by(() => [
		...SORT_OPTIONS.filter(
			(option) => (option.value !== RELEVANCE || this.wordsMatched) && this.offers(option.value)
		).map((option) => {
			const label = this.wall.source().says?.[option.value] ?? option.label;
			return option.value === SIMILARITY
				? similarityChoice(this.similarTo, label)
				: { ...option, label };
		}),
		...(this.order === RANDOM && this.offers(RANDOM) ? [RESHUFFLE_OPTION] : [])
	]);

	private choosable(key: string): boolean {
		return this.sortOptions.some(
			(option) => option.value === key && !('disabled' in option && option.disabled)
		);
	}

	readonly askedOrder = $derived.by(() =>
		this.choosable(this.order)
			? this.order
			: this.choosable(this.wallDefault)
				? this.wallDefault
				: (this.sortOptions.find((option) => this.choosable(option.value))?.value ?? this.order)
	);

	readonly sort = $derived.by(() => this.wall.fixedSort() ?? this.askedOrder);

	readonly describedMatters = $derived.by(() => this.byMeaning || this.sort === SIMILARITY);

	readonly hangsOnOpinions = $derived.by(() => {
		const asked: Record<string, string | string[] | undefined> = this.fullQuery;
		const words = [asked.q ?? ''].flat().join(' ');
		return (
			OPINION_FILTERS.some((name) => name in asked) ||
			OPINION_SORTS.has(this.sort) ||
			/(^|[\s(])(fav|rating|o_count):/i.test(words)
		);
	});

	readonly fullQuery = $derived.by(() => ({
		...bothNarrowings(this.fromAddress, this.wall.query()),
		...ownFilter(this.wall.query(), this.fromAddress),
		sort: this.sort,
		...(this.sort === RANDOM && this.askedSeed !== null ? { seed: this.askedSeed } : {}),
		...(this.byMeaning ? { meaning: '1' } : {}),
		...(this.sort === SIMILARITY && !this.byMeaning ? { meaning: '0' } : {}),
		...(this.wall.pinnable() ? { pinned_first: '1' } : {})
	}));

	readonly asked = $derived.by(() =>
		JSON.stringify(
			Object.entries(this.fullQuery)
				.filter(([name]) => name !== 'sort')
				.sort(([one], [other]) => one.localeCompare(other))
		)
	);

	async choose(next: string): Promise<void> {
		if (next === RANDOM || next === RESHUFFLE) {
			const url = new URL(address.url.href);
			url.searchParams.set('sort', RANDOM);
			url.searchParams.set('seed', String(mintSeed()));
			url.searchParams.delete('offset');
			await goto(url, { replace: true, reset: false });
			gridSort.set(RANDOM);
			return;
		}
		if (next === DEFAULT_SORT && this.wallDefault !== DEFAULT_SORT) {
			const url = new URL(address.url.href);
			if (this.byMeaning) url.searchParams.set('meaning', '1');
			url.searchParams.set('sort', DEFAULT_SORT);
			url.searchParams.delete('seed');
			url.searchParams.delete('offset');
			await goto(url, { replace: true, reset: false });
			gridSort.set(next);
			return;
		}
		gridSort.set(next);
		if (!address.url.searchParams.has('sort') && !address.url.searchParams.has('seed')) return;
		const url = new URL(address.url.href);
		url.searchParams.delete('seed');
		if (url.searchParams.get('sort') === RELEVANCE_BY_MEANING) url.searchParams.set('meaning', '1');
		url.searchParams.delete('sort');
		url.searchParams.delete('offset');
		void goto(url, { replace: true, reset: false });
	}
}
