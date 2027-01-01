<script module lang="ts">
	import { pageScroll } from '$lib/components/shell/page-scroll';
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Pager',
		category: 'composition',
		role: 'the way through a paged wall: previous, next, and where you are',
		basis: 'own',
		states: ['first page', 'middle', 'last page', 'numbered', 'joined']
	} satisfies DesignEntry;

	export interface PagerProps {
		offset: number;
		shown: number;
		total: number;
		noun?: string;
		one?: string;
		loading?: boolean;
		onfirst: () => void;
		onprevious: () => void;
		onnext: () => void;
		onlast: () => void;
		onjump: (position: number) => void;
		perPage?: number;
		joined?: boolean;
	}

	export type PageMark = { page: number } | { gap: string };

	export function pageMarks(current: number, pages: number): PageMark[] {
		if (pages <= 0) return [];
		const wanted = new Set([1, pages, current - 1, current, current + 1]);
		const kept = [...wanted].filter((page) => page >= 1 && page <= pages).sort((a, b) => a - b);
		const marks: PageMark[] = [];
		let before = 0;
		for (const page of kept) {
			if (page - before === 2) marks.push({ page: page - 1 });
			else if (page - before > 2) marks.push({ gap: `gap-${before}` });
			marks.push({ page });
			before = page;
		}
		return marks;
	}

	export type OnPaging = (pager: PagerProps | null) => void;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: bits-ui's Pagination is built around page numbers, and a wall's pager deliberately has none: a page holds what fits the window, so it says positions ("1,240-1,287 of 9,000") and the jump box takes one. */
	import Button from '$lib/components/common/Button.svelte';
	import NumberInput from '$lib/components/common/NumberInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { GREYED } from '$lib/tips/greyed';

	type Props = PagerProps;

	let {
		offset,
		shown,
		total,
		noun = 'files',
		one,
		loading = false,
		onfirst,
		onprevious,
		onnext,
		onlast,
		onjump,
		perPage,
		joined = false
	}: Props = $props();

	const page = $derived(perPage ? Math.floor(offset / perPage) + 1 : 0);
	const pages = $derived(perPage ? Math.max(1, Math.ceil(total / perPage)) : 0);
	const marks = $derived(perPage ? pageMarks(page, pages) : []);

	function toPage(wanted: number): void {
		if (!perPage) return;
		onjump((Math.min(Math.max(1, wanted), pages) - 1) * perPage + 1);
		pageScroll.toTop();
	}

	function turning(turn: () => void): () => void {
		return () => {
			turn();
			pageScroll.toTop();
		};
	}

	const count = (value: number) => value.toLocaleString();

	const said = $derived(
		total !== 1 ? noun : (one ?? (noun === 'People' ? 'Person' : noun.replace(/s$/, '')))
	);

	const first = $derived(total === 0 ? 0 : offset + 1);
	const last = $derived(Math.min(total, offset + shown));

	const does = $derived(perPage ? 'Choose a page' : 'Go to a position');
	const stands = $derived(
		total === 0
			? loading
				? ''
				: `No ${noun}`
			: `${count(first)}${joined ? ' to ' : '-'}${count(last)} of ${count(total)} ${said}`
	);

	const atStart = $derived(offset <= 0);
	const atEnd = $derived(offset + shown >= total);

	let jumping = $state(false);

	const typed = $derived(Math.min(total, offset + 1));

	function jump(wanted: number) {
		if (perPage) toPage(wanted);
		else {
			onjump(Math.min(Math.max(1, wanted), total));
			if (!joined) pageScroll.toTop();
		}
		jumping = false;
	}
</script>

<nav class="pager" aria-label="Pages">
	{#if !joined}
		<div class="steps">
			<Hint heading="First" sentence={atStart ? GREYED.firstPage : ''}>
				<Button
					icon="first_page"
					tone="ghost"
					aria-label="Go to the first page"
					disabled={atStart}
					onclick={turning(onfirst)}
				/>
			</Hint>
			<Hint heading="Previous" sentence={atStart ? GREYED.firstPage : ''}>
				<Button
					icon="chevron_left"
					tone="ghost"
					aria-label="Previous page"
					disabled={atStart}
					onclick={turning(onprevious)}
				/>
			</Hint>
		</div>
	{/if}

	{#if perPage && pages > 1 && !phoneWidth.yes}
		<ol class="numbers">
			{#each marks as mark ('page' in mark ? mark.page : mark.gap)}
				<li>
					{#if 'page' in mark}
						<Button
							tone="ghost"
							class={mark.page === page ? 'number current' : 'number'}
							aria-label="Show page {mark.page}"
							aria-current={mark.page === page ? 'page' : undefined}
							onclick={() => toPage(mark.page)}
						>
							{count(mark.page)}
						</Button>
					{:else}
						<span class="gap" aria-hidden="true">{'\u2026'}</span>
					{/if}
				</li>
			{/each}
		</ol>
	{/if}

	{#if jumping}
		<div class="jump">
			<NumberInput
				value={perPage ? page : typed}
				min={1}
				max={perPage ? pages : total}
				label={perPage ? 'Choose a page' : 'Go to position'}
				placeholder={'Go to\u2026'}
				autofocus
				width={7}
				onchange={(next) => jump(next)}
				onblur={() => (jumping = false)}
			/>
		</div>
	{:else}
		<Tooltip label={does}>
			<button
				type="button"
				class="where"
				class:joined
				onclick={() => (jumping = true)}
				aria-label={stands ? `${stands}. ${does}` : does}
			>
				{#if total === 0 && loading}

				{:else if total === 0}
					No {noun}
				{:else}
					<span class="range">{count(first)}{joined ? ' to ' : '-'}{count(last)}</span>
					<span class="of">of {count(total)} {said}</span>
					{#if joined}<Icon name="expand_more" size={16} />{/if}
				{/if}
			</button>
		</Tooltip>
	{/if}

	{#if !joined}
		<div class="steps">
			<Hint heading="Next" sentence={atEnd ? GREYED.lastPage : ''}>
				<Button
					icon="chevron_right"
					tone="ghost"
					aria-label="Next page"
					disabled={atEnd}
					onclick={turning(onnext)}
				/>
			</Hint>
			<Hint heading="Last" sentence={atEnd ? GREYED.lastPage : ''}>
				<Button
					icon="last_page"
					tone="ghost"
					aria-label="Go to the last page"
					disabled={atEnd}
					onclick={turning(onlast)}
				/>
			</Hint>
		</div>
	{/if}
</nav>

<style>
	.pager {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-3);
		block-size: var(--page-footer-height);
	}

	.steps {
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	.numbers {
		display: flex;
		align-items: center;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.numbers :global(.number) {
		min-inline-size: var(--control-height);
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}

	.numbers :global(.number.current) {
		color: var(--sift-accent);
		font-weight: 600;
	}

	.gap {
		color: var(--sift-ink-3);
		font: var(--text-data);
	}

	.where {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 12ch;
		justify-content: center;
		block-size: var(--control-height);
		padding-inline: var(--space-3);
		border: 1px solid transparent;
		border-radius: var(--radius-md);
		background: transparent;
		color: var(--sift-ink-2);
		font: var(--text-data);
		line-height: 1;
		white-space: nowrap;
		cursor: pointer;
		transition:
			background-color var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.where {
			position: relative;
		}

		.where::after {
			content: '';
			position: absolute;
			inset-block: min(0px, calc((100% - var(--touch-target)) / 2));
			inset-inline: min(0px, calc((100% - var(--touch-target)) / 2));
		}
	}

	.where.joined {
		position: relative;
		min-block-size: var(--touch-target);
	}

	.where.joined::before {
		content: '';
		position: absolute;
		inset-block: var(--space-1);
		inset-inline: 0;
		border: 1px solid var(--sift-line);
		border-radius: inherit;
	}

	.where:hover {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), transparent);
		color: var(--hover-ink);
	}

	.where:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.range {
		color: var(--sift-ink);
	}

	.of {
		color: var(--sift-ink-3);
	}

	.jump {
		display: flex;
		align-items: center;
	}

	.jump :global(input) {
		block-size: var(--control-height);
		border-color: var(--sift-accent);
		text-align: center;
	}
</style>
