<script lang="ts">
	import { onMount, untrack, type Snippet } from 'svelte';
	import { recallInterfaceState } from '$lib/shell/interface-state.svelte';
	import { filterPins } from './filter-pins';
	import BarPanel from '$lib/components/common/BarPanel.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import { FIRST_FEW } from '$lib/components/common/first-few';
	/* What the files on screen are made of, in columns with counts; it pushes the grid down, and a
	 * click filters immediately. Every count is the server's. */
	import { goto } from '$app/navigation';
	import { writeStored } from '$lib/shell/remembered.svelte';
	import {
		Button,
		DateRange,
		FirstFewEach,
		NarrowBox,
		Note,
		Pressable,
		Select,
		ShowMore,
		Hint
	} from '$lib/components/common';
	import Checkbox, { type CheckState } from '$lib/components/common/Checkbox.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import { quoted } from '$lib/search/search.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { arrivals, libraryChanges } from '$lib/library/changes.svelte';
	import {
		facetIcon,
		facetLabel,
		bandOrder,
		drawnRows,
		countsUp,
		facetValueIcon,
		facetValueLabel,
		type FacetValue as Value,
		type Subject
	} from './facet-labels';
	import {
		COLUMNS,
		columnsKey,
		facetCounts,
		isASpan as spanOf,
		matching as matchingValues,
		offeredFacets,
		rememberedColumns,
		searchedOnTheServer
	} from './facet-counts.svelte';
	import { vault } from '$lib/shell/vault.svelte';
	import { stage } from './stage.svelte';
	import type { Pointing } from './screen-bar.svelte';
	import { PRESENCE_COLUMNS } from './filter-bar.svelte';
	import { cardsSaid, emptyColumnSaid, greyedOn } from './filter-types';
	import { filtersFull } from './filter-limit';
	import FacetRows from './FacetRows.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { GREYED } from '$lib/tips/greyed';

	interface Props {
		/** Which noun is on the wall, deciding the columns; files unless said otherwise. */
		subject?: Subject;
		/** What the screen asks for, so the counts describe its set. */
		query: Record<string, string | string[]>;
		/** Turn one value of one column on or off. The bar owns how that is written down. */
		onpick: (facet: string, value: string, next?: CheckState) => void;
		/** Replace a whole named filter with one value, or clear it when the value is empty. */
		onset: (facet: string, value: string) => void;
		/** Which of the three this value of this column is in: off, included, or excluded. */
		stance: (facet: string, value: string) => CheckState;
		/** What each column is filtered by right now, so a column can be counted WITHOUT its own. */
		chosen: (facet: string) => string[];
		/** Drawn under the columns (the kept filters); applying one differs by host. */
		foot?: Snippet;
		/** A control above the columns, inside the box of the positioned panel. */
		head?: Snippet;
		/** The count the page header carries; a span column says this instead. */
		total?: number;
		/** Dimensions put first while a kept filter is edited; fixed while the edit is open. */
		lead?: string[];
		/** Spread by the columns so pointing says what will be filtered (`Narrowing.pointing`). */
		pointing?: Pointing;
		/** What the target filters by on its own control, applied to every count. */
		within?: Record<string, string | string[]>;
		/** How many filters this panel's search carries, as the server counts them. */
		carried?: number;
		/** What the wall says when nothing matches, or empty: this panel covers it. */
		none?: string;
		/** Facets every row here has one value of, left out of the columns. */
		fixed?: readonly string[];
		/** On a phone, the filter whose values are drawn in place of the rows. */
		opened?: string | null;
		/** A chosen value as its chip reads it, where the host knows a name this panel does not. */
		said?: (facet: string, value: string) => string;
		/** How many saved filters `foot` holds, and whether one is being edited there. */
		kept?: { count: number; editing: boolean };
	}

	let {
		subject = 'asset',
		query,
		onpick,
		onset,
		stance,
		chosen,
		foot,
		head,
		lead = [],
		total,
		pointing,
		within = {},
		carried = 0,
		none = '',
		fixed = [],
		opened = $bindable(null),
		said = facetValueLabel,
		kept = { count: 0, editing: false }
	}: Props = $props();

	/** What a span column says in place of a list: the count it filters, or nothing yet. */
	function matching(count: number | undefined): string {
		if (count === undefined) return 'Counting\u2026';
		return cardsSaid(subject, count);
	}

	/** A span the panel draws itself rather than a set the server counts. */
	function isASpan(key: string): boolean {
		return spanOf(subject, key);
	}

	/** The dimensions this account may ask about, for the noun on this wall. */
	const OFFERED = $derived(offeredFacets(subject, fixed));

	/* Any lead first, so paging past it lands on the ordinary next five. */
	const ORDER = $derived.by(() => {
		if (lead.length === 0) return OFFERED;
		const wanted = new Set(lead);
		return [
			...OFFERED.filter((one) => wanted.has(one.key)),
			...OFFERED.filter((one) => !wanted.has(one.key))
		];
	});

	/* Each column's dimension is remembered per noun (`facet-counts`). */

	/** The five columns to open on: the lead's, when there is one, otherwise what was remembered. */
	function seeded(led: string): string[] {
		return led ? ORDER.slice(0, COLUMNS).map((one) => one.key) : rememberedColumns(subject, fixed);
	}

	/* Seeded at init, so a press before the effect runs is not undone. */
	let showing = $state<string[]>(seeded(untrack(() => lead.join(','))));

	/** How far along the list of dimensions the columns have been paged, written by the re-seeding. */
	let from = $state(0);

	/* A lead or a noun re-seeds the columns, keyed on a string as `lead = []` is new each read. */
	const led = $derived(lead.join(','));
	const seedOn = $derived(`${subject}|${led}`);
	let seededFor: string = untrack(() => `${subject}|${lead.join(',')}`);

	$effect(() => {
		const now = seedOn;
		untrack(() => {
			if (seededFor === now) return;
			seededFor = now;
			from = 0;
			showing = seeded(led);
		});
	});

	/** The filters counted: the columns, or the one a phone has open. Its rows ask what the bar
	 *  asked ahead, which says whether the search was refused. */
	const drawn = $derived(
		phoneWidth.yes && OFFERED.some((one) => one.key === opened) ? [opened as string] : showing
	);

	/* Remembered from what is true; not while a lead holds. */
	$effect(() => {
		if (led.length > 0) return;
		const noun = subject;
		const columns = showing;
		/* Not before seeding for this noun, or the last wall's columns land under the new key. */
		if (seededFor !== `${noun}|${led}`) return;
		writeStored(columnsKey(noun), columns.join(','));
	});

	/* `added:` as a calendar range, read from `query`, since a Theater cell's search is its own. */
	const span = $derived.by(() => {
		// One span: a repeated parameter was hand-written, and the server reads the last.
		const held = query.added;
		const only = Array.isArray(held) ? (held.at(-1) ?? '') : (held ?? '');
		const [from, to] = only.split('..');
		return { from: from || undefined, to: to || undefined };
	});

	function setSpan(next: { from?: string; to?: string }) {
		// One end alone is still a range: `added:<from>..` is "since then", which the server reads.
		if (!next.from && !next.to) return onset('added', '');
		onset('added', `${next.from ?? ''}..${next.to ?? ''}`);
	}

	function pageBy(step: number) {
		const next = Math.max(0, Math.min(ORDER.length - COLUMNS, from + step));
		if (next === from) return;
		from = next;
		showing = ORDER.slice(from, from + COLUMNS).map((one) => one.key);
	}

	/* Choosing a dimension already on screen EXCHANGES the two columns: five slots, no duplicates. */
	function swap(at: number, key: string) {
		const already = showing.indexOf(key);
		showing = showing.map((each, index) =>
			index === at ? key : index === already ? showing[at] : each
		);
	}

	/* The store's counts, asked by the bar as the screen settles; a span is never asked about. */
	const question = $derived({
		noun: subject,
		facets: drawn.filter((facet) => !isASpan(facet)),
		query,
		within
	});
	const answer = $derived(facetCounts.answerTo(question));

	/* The numbers on screen stay while a new question is out; "Counting..." only before any. */
	let landed = $state<Record<string, Value[]>>({});
	const counts = $derived<Record<string, Value[]>>(
		Object.fromEntries(
			Object.entries(landed).map(([facet, rows]) => [facet, drawnRows(facet, rows)])
		)
	);
	const asking = $derived(answer === undefined);
	$effect(() => {
		if (answer !== undefined) landed = answer;
	});

	/** The text a column's box asked the server for whose read failed. */
	let unread = $state<Record<string, string>>({});

	/** A column whose read failed says so: drawn empty, it would say there is nothing to pick. */
	function couldNotRead(facet: string): boolean {
		const text = (narrowing[facet] ?? '').trim();
		return (
			facetCounts.failedOf(question).includes(facet) || (text !== '' && unread[facet] === text)
		);
	}

	/* A search of files that the server refused whole, and one that holds all the filters it can: a
	   row not ticked is greyed, and a ticked one still comes off. */
	const refused = $derived(facetCounts.refusalOf(question));
	const full = $derived(
		subject === 'asset' && facetCounts.most !== null && carried >= facetCounts.most
			? filtersFull(facetCounts.most)
			: ''
	);

	const unreadValues = $derived(facetCounts.unreadOf(question));
	const says = $derived(refused !== null || unreadValues.length > 0 || full !== '' || none !== '');

	/* Decided for the search, not by column: a column is counted without its own filters, so it can
	   be answered, and be empty, under a search refused whole. */
	const over = $derived(
		refused !== null ||
			(subject === 'asset' && facetCounts.most !== null && carried > facetCounts.most)
	);

	/** A date range that would be one filter more. */
	const noSpan = $derived(full !== '' && !span.from && !span.to);

	function adds(facet: string, value: string): boolean {
		return full !== '' && picked(facet, value) === 'off';
	}

	/* Also asked for a question the bar did not ask, and on every bell. */
	$effect(() => {
		void libraryChanges.generation;
		void arrivals.generation;
		facetCounts.ask(question);
	});

	/* How far each column is open, the first few and then a step a press. */
	const steps = new FirstFewEach();
	let narrowing = $state<Record<string, string>>({});

	/** A ladder in its own order (`bandOrder`), since count order scrambles it. */
	function inBandOrder(facet: string, rows: Value[]): Value[] | null {
		/* A column of numbers (an age, an O count) is its own ladder: ascending, by the number. */
		if (countsUp(facet))
			return [...rows].sort((one, other) => Number(one.value) - Number(other.value));
		const ladder = bandOrder(facet);
		if (!ladder) return null;
		const at = (row: Value) => {
			const found = ladder.indexOf(row.value);
			// A band this client does not know sinks rather than vanishing; `sort` is stable.
			return found === -1 ? ladder.length : found;
		};
		return [...rows].sort((one, other) => at(one) - at(other));
	}

	/* What the server found for a box that asks it, by column, for the text it was asked. */
	let found = $state<Record<string, { text: string; asked: number; values: Value[] }>>({});

	/* A new set to count over, or a bell, and what was found is asked again. It stays drawn until
	   the answer lands: emptying the list on every pick would shut the panel and open it again. */
	let askedOf = $state(0);
	$effect(() => {
		void question;
		void libraryChanges.generation;
		void arrivals.generation;
		untrack(() => (askedOf += 1));
	});

	/* Hidden opened or locked, and what was found goes immediately: it may name what is Hidden. */
	$effect(() => {
		void vault.generation;
		untrack(() => (found = {}));
	});

	/* Asked a moment after the last key, the answer on its way stopped by the next one. */
	const ASK_AFTER_MS = 150;
	$effect(() => {
		const asked = drawn
			.filter((facet) => searchedOnTheServer(subject, facet))
			.map((facet) => [facet, (narrowing[facet] ?? '').trim()] as const)
			.filter(
				([facet, text]) => text && (found[facet]?.text !== text || found[facet]?.asked !== askedOf)
			);
		if (asked.length === 0) return;
		const round = askedOf;
		const now = untrack(() => question);
		const abort = new AbortController();
		const timer = setTimeout(() => {
			for (const [facet, text] of asked) {
				/* An answer to text typed over since is nobody's: it never replaces a newer one. */
				matchingValues(now, facet, text, abort.signal).then(
					(values) => {
						if (abort.signal.aborted) return;
						found = { ...found, [facet]: { text, asked: round, values } };
						unread = { ...unread, [facet]: '' };
					},
					() => {
						if (!abort.signal.aborted) unread = { ...unread, [facet]: text };
					}
				);
			}
		}, ASK_AFTER_MS);
		return () => {
			clearTimeout(timer);
			abort.abort();
		};
	});

	/** A column filtered by its box, matched on words and stored values alike. */
	function narrowedFrom(facet: string): Value[] {
		const top = new Set(heads(facet));
		const needle = (narrowing[facet] ?? '').trim().toLowerCase();
		/* Until the server answers, what is held and what was last found are filtered here, so one
		   more letter never empties a list whose names only the server holds. */
		const answer = needle && searchedOnTheServer(subject, facet) ? found[facet] : undefined;
		if (answer?.text.toLowerCase() === needle) return answer.values;
		const held = (counts[facet] ?? []).filter((one) => !top.has(one));
		const names = new Set(held.map((one) => one.value));
		const all = [...held, ...(answer?.values ?? []).filter((one) => !names.has(one.value))];
		const kept = needle
			? all.filter(
					(one) =>
						nameOf(facet, one).toLowerCase().includes(needle) ||
						one.value.toLowerCase().includes(needle)
				)
			: all;
		return inBandOrder(facet, kept) ?? kept;
	}

	/* Worked out once per change rather than once per row drawn: a column holds up to 200 values. */
	const narrowedOf = $derived(
		Object.fromEntries(drawn.map((facet) => [facet, narrowedFrom(facet)]))
	);

	function narrowed(facet: string): Value[] {
		return narrowedOf[facet] ?? narrowedFrom(facet);
	}

	/* Has and No are rows of the list like any other, so every column opens on the same number. */
	function stepsOf(facet: string) {
		return steps.of(facet, () => heads(facet).length + narrowed(facet).length);
	}

	/** The rows drawn: Has and No, then as many values as the cut leaves room for. */
	function shown(facet: string): Value[] {
		const top = heads(facet);
		return [...top, ...valuesFor(facet, Math.max(0, stepsOf(facet).shown - top.length))];
	}

	/**
	 * The first `room` values. One picked past them is drawn first, in place of the last not picked:
	 * always as many rows, and a tick on a row in sight moves none.
	 */
	function valuesFor(facet: string, room: number): Value[] {
		const all = narrowed(facet);
		const kept = all.slice(0, room);
		const brought: Value[] = [];
		for (const row of all.slice(room)) {
			if (picked(facet, row.value) === 'off') continue;
			const spare = kept.findLastIndex((one) => picked(facet, one.value) === 'off');
			if (spare === -1) break;
			kept.splice(spare, 1);
			brought.push(row);
		}
		if (brought.length === 0) return kept;
		return inBandOrder(facet, [...brought, ...kept]) ?? [...brought, ...kept];
	}

	/** A box past the cut, so a column offering "View N more" always has one. */
	function needsABox(facet: string): boolean {
		// A box the server answers finds values the list does not hold, however short the list; an
		// empty column has none to find, and text already typed keeps its box so it can be changed.
		if (searchedOnTheServer(subject, facet))
			return counts[facet]?.length !== 0 || (narrowing[facet] ?? '').trim() !== '';
		// A ladder too: it is cut like the rest, so it gets the same way through.
		return (counts[facet] ?? []).length > FIRST_FEW;
	}

	/** "Has" and "No" on a named-thing column: above its values, never filtered by the box. */
	function headsFrom(facet: string): Value[] {
		if (!(subject === 'asset' ? PRESENCE_COLUMNS.includes(facet) : facet === 'tags')) return [];
		const rows = counts[facet] ?? [];
		// Has before No, whatever their counts: the walls of things send them in count order.
		return ['any', 'none'].flatMap((value) => rows.filter((one) => one.value === value));
	}

	const headsOf = $derived(Object.fromEntries(drawn.map((facet) => [facet, headsFrom(facet)])));

	function heads(facet: string): Value[] {
		return headsOf[facet] ?? headsFrom(facet);
	}

	/** What a value reads as: the server's `label` first, else derived (`facet-labels`). */
	function nameOf(facet: string, row: Value): string {
		return row.label ?? facetValueLabel(facet, row.value);
	}

	/* Alphabetical, unlike the columns, so a list being read is guessable. */
	/* The User's pinned filter types first, in the order pinned; the rest by name. */
	const pins = filterPins();

	/* Every filter this wall does not offer, under the rest, greyed with why (`filter-types`). */
	const GREYED_AT = 'greyed:';
	const greyed = $derived(greyedOn(subject, { isAdmin: session.isAdmin, fixed }));
	const options = $derived([
		...pins.order(
			OFFERED.map((one) => ({ value: one.key, label: one.label })).sort((a, b) =>
				a.label.localeCompare(b.label)
			)
		),
		...greyed.map((one) => ({
			value: `${GREYED_AT}${one.type}`,
			label: one.label,
			note: one.why,
			unavailable: true
		}))
	]);

	/* A phone's rows: the pinned types first, as the chooser lists them, each with what it filters to. */
	const lines = $derived(
		pins
			.order(ORDER.map((one) => ({ value: one.key, label: one.label })))
			.map(({ value: key, label }) => ({
				key,
				label,
				icon: facetIcon(key, subject),
				chosen: chosen(key).map((value) => ({
					value,
					text: said(key, value),
					refused: stance(key, value) === 'out'
				}))
			}))
	);

	/** A chooser row's mark: a column's own, or a greyed type's. */
	function markOf(value: string) {
		if (!value.startsWith(GREYED_AT)) return facetIcon(value, subject);
		return greyed.find((one) => `${GREYED_AT}${one.type}` === value)?.icon;
	}
	onMount(() => void recallInterfaceState());

	/** Which of the three a row is in, so it reads as chosen, refused, or merely clickable. */
	function picked(facet: string, value: string): CheckState {
		return stance(facet, value);
	}

	/* How many of a column's own values are chosen, said over its heading so it reads as multi-select. */
	function pickedCount(facet: string): number {
		return chosen(facet).length;
	}
</script>

<!-- One value of one column: the whole row is the press. -->
{#snippet valueRow(facet: string, row: Value)}
	{@const state = picked(facet, row.value)}
	<li>
		<!-- The whole row is the target; two nested controls would be two answers to one click. -->
		<Hint
			heading={nameOf(facet, row)}
			sentence={adds(facet, row.value) ? full : ''}
			onlyWhy
			stretch
			shrinks
		>
			<Pressable
				class="value {state}"
				feedback="wash"
				radius="md"
				aria-pressed={state !== 'off'}
				disabled={adds(facet, row.value)}
				onclick={() => onpick(facet, row.value)}
			>
				<span class="mark">
					<Checkbox {state} mark />
				</span>
				{#if facetValueIcon(facet, row.value)}
					<!-- The author's mark, before the word that names it. -->
					<span class="glyph">
						<Icon name={facetValueIcon(facet, row.value)!} size={16} />
					</span>
				{/if}
				<span class="name">{nameOf(facet, row)}</span>
				<!-- `count`, not `files`: on a wall of people the number is people. -->
				<span class="files">{counted(row.count)}</span>
			</Pressable>
		</Hint>
	</li>
{/snippet}

<!-- What the search says about itself: refused, full, or matching nothing. -->
{#snippet limits()}
	{#if refused}
		<Problem message={refused} />
	{:else if unreadValues.length > 0}
		{#each unreadValues as sentence (sentence)}<Problem message={sentence} />{/each}
	{:else if full === ''}
		<div role="status"><Note>{none}</Note></div>
	{:else if carried === facetCounts.most || !asking}
		<div role="status"><Note>{full}</Note></div>
	{/if}
{/snippet}

<!-- What is asked over a filter's list: the span's two days, or the box that filters it. -->
{#snippet asked(facet: string)}
	<!-- A date is a span: the field takes the column, and its calendar opens over the panel. -->
	{#if isASpan(facet)}
		<div class="when">
			<Hint heading="Added between" sentence={noSpan ? full : ''} onlyWhy stretch>
				<DateRange value={span} onchange={setSpan} label="Added between" disabled={noSpan}>
					{#snippet beside()}
						{#if span.from || span.to}
							<Button tone="quiet" onclick={() => onset('added', '')}>Clear</Button>
						{/if}
					{/snippet}
				</DateRange>
			</Hint>
		</div>
	{:else if needsABox(facet)}
		<NarrowBox
			value={narrowing[facet] ?? ''}
			oninput={(event) => (narrowing[facet] = event.currentTarget.value)}
			label="Filter the {facetLabel(facet, subject)} list"
		/>
	{/if}

	{#if couldNotRead(facet)}
		<Problem
			message="{facetLabel(facet, subject)} couldn't be loaded. Reload the page to try again."
		/>
	{/if}
{/snippet}

{#snippet rowsOf(facet: string)}
	<ul>
		{#each shown(facet) as row (row.value)}
			{@render valueRow(facet, row)}
		{/each}
		{#if shown(facet).length === 0 && !couldNotRead(facet) && !over}
			<!-- An empty column stays, so the panel never reshuffles. -->
			<li class="none">
				{asking
					? 'Counting\u2026'
					: isASpan(facet)
						? matching(total)
						: (narrowing[facet] ?? '').trim()
							? 'Nothing matches what you typed.'
							: emptyColumnSaid(subject, facet)}
			</li>
		{/if}
	</ul>
{/snippet}

{#if phoneWidth.yes}
	<FacetRows
		rows={lines}
		{pins}
		{greyed}
		bind:opened
		saved={kept.count}
		editing={kept.editing}
		{foot}
	>
		{#snippet values(facet)}
			<section class="column whole">
				{@render asked(facet)}
				{@render rowsOf(facet)}
				<ShowMore of={stepsOf(facet)} count={false} />
			</section>
		{/snippet}
	</FacetRows>
	<!-- At the foot, so a sentence that comes moves no row from under the finger. -->
	{#if says}<div class="limit under">{@render limits()}</div>{/if}
{:else}
	<BarPanel label="Filter by" row>
		{#if head}
			<!-- What the columns are ABOUT, on a row of its own above them. -->
			<div class="head">{@render head()}</div>
		{/if}
		{#if subject === 'asset' || says}
			<!-- Kept in sight as the columns scroll: the wall under a tall panel is covered. Its line is
			     there before it says anything, or at the foot, so a tick never moves a row off the pointer. -->
			<div class="says" class:kept={says} class:below={subject !== 'asset'}>
				{#if says}
					<div class="limit">
						{@render limits()}
					</div>
				{/if}
			</div>
		{/if}
		<Hint heading="Earlier filters" sentence={from === 0 ? GREYED.firstFilters : ''}>
			<Button
				tone="ghost"
				icon="chevron_left"
				aria-label="Show earlier filters"
				disabled={from === 0}
				onclick={() => pageBy(-COLUMNS)}
			/>
		</Hint>

		<!-- The whole block of columns spreads `pointing`, so crossing a gap does not blink the wash. -->
		<div {...pointing} class="columns">
			{#each showing as facet, at (at)}
				<section class="column">
					<div class="asks">
						<!-- How many this column is filtered by, over its heading. The line is there in every
						     column before it says anything, so the first pick moves nothing. -->
						<p class="picked">
							{pickedCount(facet) > 0 ? `${pickedCount(facet)} chosen` : ''}
						</p>
						<!-- The header is a dropdown, so every filter is one click from any column. -->
						<Select
							value={facet}
							{options}
							label="What this column shows"
							{pins}
							portalTo={stage.whatFillsTheWindow}
							onValueChange={(next) => swap(at, next)}
						>
							<!-- The dimension's mark, in the chooser and the heading, taking no width. -->
							{#snippet preview(option)}
								{@const mark = markOf(option.value)}
								<!-- Every heading's mark in the ordinary ink: a heading found nothing on its own. -->
								{#if mark}
									<Icon name={mark} size={16} />
								{/if}
							{/snippet}
						</Select>

						{@render asked(facet)}
					</div>

					<div class="listed">
						<!-- The column scrolls like every region; its ceiling is on this file's own box. -->
						<div class="column-box">
							<Scroller>
								{@render rowsOf(facet)}
							</Scroller>
						</div>

						<!-- Expands IN PLACE and in steps, never a sheet over the results. -->
						<ShowMore of={stepsOf(facet)} count={false} />
					</div>
				</section>
			{/each}
		</div>

		<Hint
			heading="Further filters"
			sentence={from >= ORDER.length - COLUMNS ? GREYED.lastFilters : ''}
		>
			<Button
				tone="ghost"
				icon="chevron_right"
				aria-label="Show further filters"
				disabled={from >= ORDER.length - COLUMNS}
				onclick={() => pageBy(COLUMNS)}
			/>
		</Hint>

		<!-- Under the columns, inside the same panel (`SavedFilters`); nothing when the host offers none. -->
		{#if foot}
			<div class="foot">{@render foot()}</div>
		{/if}
	</BarPanel>
{/if}

<style>
	/* Every column is one track; the calendar floats over the panel. */

	/* The foot and head take their own lines, inset by the paging arrows' width. */
	.head {
		flex-basis: 100%;
		min-inline-size: 0;
		padding-inline: calc(var(--space-8) + var(--space-2));
	}

	/* One line, whether it says something or not. */
	.says {
		flex-basis: 100%;
		min-block-size: 1lh;
		padding-inline: calc(var(--space-8) + var(--space-2));
		font: var(--text-body-sm);
	}

	/* Stays in sight while a panel taller than the window scrolls under it. */
	.says.kept {
		position: sticky;
		inset-block-start: 0;
		z-index: 1;
		background: var(--sift-surface-2);
	}

	/* At the foot, where it takes no room from the rows above it. */
	.says.below {
		order: 1;
		inset-block: auto 0;
	}

	.limit :global(.note) {
		max-inline-size: none;
	}

	.limit.under {
		position: sticky;
		inset-block-end: 0;
		background: var(--sift-surface-2);
	}

	/* The height of the line, or taking a filter off a refused search would move the rows. */
	.limit :global(.problem) {
		margin-block: 0;
		padding-block: 0;
	}

	.foot {
		flex-basis: 100%;
		display: grid;
		gap: var(--space-3);
		padding-inline: calc(var(--space-8) + var(--space-2));
	}

	/* No arrows to clear when the columns are stacked; the same breakpoint as `.columns`. */
	@media (max-width: 900px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.says,
		.foot {
			padding-inline: 0;
		}

		/* The sentence takes several lines here, so no line is kept for it and it stands at the foot. */
		.says:not(.kept) {
			display: none;
		}

		.says.kept {
			order: 1;
			inset-block: auto 0;
		}
	}

	.columns {
		display: grid;
		grid-template-columns: repeat(5, minmax(0, 1fr));
		gap: var(--space-4);
		flex: 1;
		min-width: 0;
	}

	/* On a narrow screen the columns become one, still pushing the grid down. */
	@media (max-width: 900px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.columns {
			grid-template-columns: 1fr;
		}
	}

	/* One line, whether it says something or not, over the middle of its column's heading. */
	.picked {
		margin: 0;
		min-block-size: 1lh;
		color: var(--sift-accent-text);
		font: var(--text-micro);
		text-align: center;
	}

	/* Two rows every column shares: what is asked over the list, as tall as the tallest of them, then
	   the list. So a column with no box starts its rows level with the ones that have one. */
	.column {
		display: grid;
		grid-row: span 2;
		grid-template-rows: subgrid;
		grid-template-columns: minmax(0, 1fr);
		row-gap: var(--space-2);
		min-width: 0;
	}

	.asks,
	.listed {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	.column ul {
		display: flex;
		flex-direction: column;
		gap: var(--space-half);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	/* One `minmax(0, 1fr)` row gives the scroller a definite height. */
	.column-box {
		display: grid;
		grid-template-rows: minmax(0, 1fr);
		max-block-size: var(--drop-list-cap);
	}

	/* One filter's values, the width of the phone's sheet, which is what scrolls them. */
	.whole {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	/* The presses under a long column, centred under it. */
	.column :global(.show-more) {
		justify-content: center;
	}

	/* Box, name, count: the name takes the free space, so counts sit hard right. */
	.column :global(.value) {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		width: 100%;
		padding: var(--space-1) var(--space-2);
		color: var(--sift-ink-2);
		font: var(--text-label);
		text-align: start;
		/* The change steps over --dur-instant rather than happening between frames. */
		transition:
			color var(--dur-instant) var(--ease),
			background var(--dur-instant) var(--ease);
	}

	/* A finger's height for a row on a phone, as every list of rows there. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.column :global(.value) {
			min-block-size: var(--touch-target);
		}
	}

	.column :global(.value:hover) {
		color: var(--sift-ink);
	}

	.column :global(.value.on) {
		background: var(--sift-accent-bg);
		color: var(--sift-accent-text);
	}

	/* Refused, in the refusal colour; two tints of one hue could not be told apart. */
	.column :global(.value.out) {
		background: var(--sift-bad-bg);
		color: var(--sift-bad-text);
	}

	/* Struck through as well as tinted: the row reads as refused even in monochrome. */
	.column :global(.value.out .name) {
		text-decoration: line-through;
		text-decoration-thickness: 1px;
	}

	/* The box does not take the click: the whole row does. See the markup. */
	.mark {
		display: inline-flex;
		pointer-events: none;
	}

	/* The author's mark on an Enriched by or Created by row, in the accent, as on the card. */
	.glyph {
		display: inline-flex;
		flex: none;
		color: var(--sift-accent-text);
	}

	/* Takes the leftover width, so the count sits right; ellipsises rather than widen the track. */
	.name {
		flex: 1;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		text-align: start;
	}

	/* The count is the server's, scoped to this account and narrowed to this screen. */
	.files {
		flex: none;
		color: var(--sift-ink-3);
		font: var(--text-data);
	}

	/* Readable ink: whether the column is empty or still counting is read. */
	.none {
		padding: var(--space-1) var(--space-2);
		color: var(--sift-ink-3);
		font: var(--text-label);
	}

	/* At the top of the column; `flex-basis: 100%` would push it to the bottom. */
	.when {
		display: block;
	}
</style>
