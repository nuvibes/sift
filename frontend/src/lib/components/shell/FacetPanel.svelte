<script lang="ts">
	import { onMount, untrack, type Snippet } from 'svelte';
	import { recallInterfaceState } from '$lib/shell/interface-state.svelte';
	import { filterPins } from './filter-pins';
	import BarPanel from '$lib/components/common/BarPanel.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import { FIRST_FEW } from '$lib/components/common/first-few';
	import { goto } from '$app/navigation';
	import { writeStored } from '$lib/shell/remembered.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import DateRange from '$lib/components/common/DateRange.svelte';
	import NarrowBox from '$lib/components/common/NarrowBox.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { FirstFewEach } from '$lib/components/common/show-more.svelte';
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
		subject?: Subject;
		query: Record<string, string | string[]>;
		onpick: (facet: string, value: string, next?: CheckState) => void;
		onset: (facet: string, value: string) => void;
		stance: (facet: string, value: string) => CheckState;
		chosen: (facet: string) => string[];
		foot?: Snippet;
		picks?: Snippet;
		head?: Snippet;
		total?: number;
		lead?: string[];
		pointing?: Pointing;
		within?: Record<string, string | string[]>;
		carried?: number;
		none?: string;
		fixed?: readonly string[];
		opened?: string | null;
		said?: (facet: string, value: string) => string;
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
		picks,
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

	function matching(count: number | undefined): string {
		if (count === undefined) return 'Counting\u2026';
		return cardsSaid(subject, count);
	}

	function isASpan(key: string): boolean {
		return spanOf(subject, key);
	}

	const OFFERED = $derived(offeredFacets(subject, fixed));

	const ORDER = $derived.by(() => {
		if (lead.length === 0) return OFFERED;
		const wanted = new Set(lead);
		return [
			...OFFERED.filter((one) => wanted.has(one.key)),
			...OFFERED.filter((one) => !wanted.has(one.key))
		];
	});

	function seeded(led: string): string[] {
		return led ? ORDER.slice(0, COLUMNS).map((one) => one.key) : rememberedColumns(subject, fixed);
	}

	let showing = $state<string[]>(seeded(untrack(() => lead.join(','))));

	let from = $state(0);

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

	const drawn = $derived(
		phoneWidth.yes && OFFERED.some((one) => one.key === opened) ? [opened as string] : showing
	);

	$effect(() => {
		if (led.length > 0) return;
		const noun = subject;
		const columns = showing;
		if (seededFor !== `${noun}|${led}`) return;
		writeStored(columnsKey(noun), columns.join(','));
	});

	const span = $derived.by(() => {
		const held = query.added;
		const only = Array.isArray(held) ? (held.at(-1) ?? '') : (held ?? '');
		const [from, to] = only.split('..');
		return { from: from || undefined, to: to || undefined };
	});

	function setSpan(next: { from?: string; to?: string }) {
		if (!next.from && !next.to) return onset('added', '');
		onset('added', `${next.from ?? ''}..${next.to ?? ''}`);
	}

	function pageBy(step: number) {
		const next = Math.max(0, Math.min(ORDER.length - COLUMNS, from + step));
		if (next === from) return;
		from = next;
		showing = ORDER.slice(from, from + COLUMNS).map((one) => one.key);
	}

	function swap(at: number, key: string) {
		const already = showing.indexOf(key);
		showing = showing.map((each, index) =>
			index === at ? key : index === already ? showing[at] : each
		);
	}

	const question = $derived({
		noun: subject,
		facets: drawn.filter((facet) => !isASpan(facet)),
		query,
		within
	});
	const answer = $derived(facetCounts.answerTo(question));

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

	let unread = $state<Record<string, string>>({});

	function couldNotRead(facet: string): boolean {
		const text = (narrowing[facet] ?? '').trim();
		return (
			facetCounts.failedOf(question).includes(facet) || (text !== '' && unread[facet] === text)
		);
	}

	const refused = $derived(facetCounts.refusalOf(question));
	const full = $derived(
		subject === 'asset' && facetCounts.most !== null && carried >= facetCounts.most
			? filtersFull(facetCounts.most)
			: ''
	);

	const unreadValues = $derived(facetCounts.unreadOf(question));
	const says = $derived(refused !== null || unreadValues.length > 0 || full !== '' || none !== '');

	const over = $derived(
		refused !== null ||
			(subject === 'asset' && facetCounts.most !== null && carried > facetCounts.most)
	);

	const noSpan = $derived(full !== '' && !span.from && !span.to);

	function adds(facet: string, value: string): boolean {
		return full !== '' && picked(facet, value) === 'off';
	}

	$effect(() => {
		void libraryChanges.generation;
		void arrivals.generation;
		facetCounts.ask(question);
	});

	const steps = new FirstFewEach();
	let narrowing = $state<Record<string, string>>({});

	function inBandOrder(facet: string, rows: Value[]): Value[] | null {
		if (countsUp(facet))
			return [...rows].sort((one, other) => Number(one.value) - Number(other.value));
		const ladder = bandOrder(facet);
		if (!ladder) return null;
		const at = (row: Value) => {
			const found = ladder.indexOf(row.value);
			return found === -1 ? ladder.length : found;
		};
		return [...rows].sort((one, other) => at(one) - at(other));
	}

	let found = $state<Record<string, { text: string; asked: number; values: Value[] }>>({});

	let askedOf = $state(0);
	$effect(() => {
		void question;
		void libraryChanges.generation;
		void arrivals.generation;
		untrack(() => (askedOf += 1));
	});

	$effect(() => {
		void vault.generation;
		untrack(() => (found = {}));
	});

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

	function narrowedFrom(facet: string): Value[] {
		const top = new Set(heads(facet));
		const needle = (narrowing[facet] ?? '').trim().toLowerCase();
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

	const narrowedOf = $derived(
		Object.fromEntries(drawn.map((facet) => [facet, narrowedFrom(facet)]))
	);

	function narrowed(facet: string): Value[] {
		return narrowedOf[facet] ?? narrowedFrom(facet);
	}

	function stepsOf(facet: string) {
		return steps.of(facet, () => heads(facet).length + narrowed(facet).length);
	}

	function shown(facet: string): Value[] {
		const top = heads(facet);
		return [...top, ...valuesFor(facet, Math.max(0, stepsOf(facet).shown - top.length))];
	}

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

	function needsABox(facet: string): boolean {
		if (searchedOnTheServer(subject, facet))
			return counts[facet]?.length !== 0 || (narrowing[facet] ?? '').trim() !== '';
		return (counts[facet] ?? []).length > FIRST_FEW;
	}

	function headsFrom(facet: string): Value[] {
		if (!(subject === 'asset' ? PRESENCE_COLUMNS.includes(facet) : facet === 'tags')) return [];
		const rows = counts[facet] ?? [];
		return ['any', 'none'].flatMap((value) => rows.filter((one) => one.value === value));
	}

	const headsOf = $derived(Object.fromEntries(drawn.map((facet) => [facet, headsFrom(facet)])));

	function heads(facet: string): Value[] {
		return headsOf[facet] ?? headsFrom(facet);
	}

	function nameOf(facet: string, row: Value): string {
		return row.label ?? facetValueLabel(facet, row.value);
	}

	const pins = filterPins();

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

	function markOf(value: string) {
		if (!value.startsWith(GREYED_AT)) return facetIcon(value, subject);
		return greyed.find((one) => `${GREYED_AT}${one.type}` === value)?.icon;
	}
	onMount(() => void recallInterfaceState());

	function picked(facet: string, value: string): CheckState {
		return stance(facet, value);
	}

	function pickedCount(facet: string): number {
		return chosen(facet).length;
	}
</script>

{#snippet valueRow(facet: string, row: Value)}
	{@const state = picked(facet, row.value)}
	<li>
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
					<span class="glyph">
						<Icon name={facetValueIcon(facet, row.value)!} size={16} />
					</span>
				{/if}
				<span class="name">{nameOf(facet, row)}</span>
				<span class="files">{counted(row.count)}</span>
			</Pressable>
		</Hint>
	</li>
{/snippet}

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

{#snippet asked(facet: string)}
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
			<li class="none">
				{asking
					? 'Counting\u2026'
					: isASpan(facet)
						? matching(total)
						: (narrowing[facet] ?? '').trim()
							? 'No matches.'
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
	{#if says}<div class="limit under">{@render limits()}</div>{/if}
{:else}
	<div class="room">
		<BarPanel label="Filter by" row>
			{#if head}
				<div class="head">{@render head()}</div>
			{/if}
			{#if subject === 'asset' || says}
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
					aria-label="Show previous filters"
					disabled={from === 0}
					onclick={() => pageBy(-COLUMNS)}
				/>
			</Hint>

			<div {...pointing} class="columns">
				{#each showing as facet, at (at)}
					<section class="column">
						<div class="asks">
							<p class="picked">
								{pickedCount(facet) > 0 ? `${pickedCount(facet)} chosen` : ''}
							</p>
							<Select
								value={facet}
								{options}
								label="What this column shows"
								{pins}
								portalTo={stage.whatFillsTheWindow}
								onValueChange={(next) => swap(at, next)}
							>
								{#snippet preview(option)}
									{@const mark = markOf(option.value)}
									{#if mark}
										<Icon name={mark} size={16} />
									{/if}
								{/snippet}
							</Select>

							{@render asked(facet)}
						</div>

						<div class="listed">
							<div class="column-box">
								<Scroller>
									{@render rowsOf(facet)}
								</Scroller>
							</div>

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
					aria-label="Show more filters"
					disabled={from >= ORDER.length - COLUMNS}
					onclick={() => pageBy(COLUMNS)}
				/>
			</Hint>

			{#if foot}
				<div class="foot">{@render foot()}</div>
			{/if}
			{#if picks}
				<div class="picks">{@render picks()}</div>
			{/if}
		</BarPanel>
	</div>
{/if}

<style>
	.room {
		container: filters / inline-size;
	}

	.head {
		flex-basis: 100%;
		min-inline-size: 0;
		padding-inline: calc(var(--space-8) + var(--space-2));
	}

	.says {
		flex-basis: 100%;
		min-block-size: 1lh;
		padding-inline: calc(var(--space-8) + var(--space-2));
		font: var(--text-body-sm);
	}

	.says.kept {
		position: sticky;
		inset-block-start: 0;
		z-index: 1;
		background: var(--sift-surface-2);
	}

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

	.picks {
		flex-basis: 100%;
		order: 2;
		position: sticky;
		inset-block-end: 0;
		z-index: 1;
		display: flex;
		align-items: center;
		gap: var(--space-2);
		padding-inline: calc(var(--space-8) + var(--space-2));
		background: var(--sift-surface-2);
	}

	.says.below.kept ~ .picks {
		position: static;
	}

	@container filters (max-width: 800px) {
		.says,
		.foot,
		.picks {
			padding-inline: 0;
		}

		.says.kept ~ .picks {
			position: static;
		}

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

	@container filters (max-width: 800px) {
		.columns {
			grid-template-columns: 1fr;
		}
	}

	.picked {
		margin: 0;
		min-block-size: 1lh;
		color: var(--sift-accent-text);
		font: var(--text-micro);
		text-align: center;
	}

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

	.column-box {
		display: grid;
		grid-template-rows: minmax(0, 1fr);
		max-block-size: var(--drop-list-cap);
	}

	.whole {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.column :global(.show-more) {
		justify-content: center;
	}

	.column.column :global(.value) {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		width: 100%;
		padding: var(--space-1) var(--space-2);
		color: var(--sift-ink-2);
		font: var(--text-label);
		text-align: start;
		transition:
			color var(--dur-instant) var(--ease),
			background var(--dur-instant) var(--ease);
	}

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

	.column :global(.value.out) {
		background: var(--sift-bad-bg);
		color: var(--sift-bad-text);
	}

	.column :global(.value.out .name) {
		text-decoration: line-through;
		text-decoration-thickness: 1px;
	}

	.mark {
		display: inline-flex;
		pointer-events: none;
	}

	.glyph {
		display: inline-flex;
		flex: none;
		color: var(--sift-accent-text);
	}

	.name {
		flex: 1;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		text-align: start;
	}

	.files {
		flex: none;
		color: var(--sift-ink-3);
		font: var(--text-data);
	}

	.none {
		padding: var(--space-1) var(--space-2);
		color: var(--sift-ink-3);
		font: var(--text-label);
	}

	.when {
		display: block;
	}
</style>
