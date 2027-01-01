<script lang="ts" module>
	export function shiftInto(left: number, width: number, start: number, end: number): number {
		if (left + width > end) return Math.max(start, end - width) - left;
		return left < start ? start - left : 0;
	}
</script>

<script lang="ts">
	/* WHY NOT SHARED: button: a row here is a listbox OPTION, not a button. */
	import { counted } from '$lib/entity/entity-counts';
	import Button from '$lib/components/common/Button.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import MarkedText from '$lib/components/common/MarkedText.svelte';
	import { fromBar } from '$lib/shell/motion.svelte';
	import { searchBox, type Remembered, type Row } from '$lib/search/search.svelte';
	import { rowKind } from './search-kinds';

	interface Props {
		showing: boolean;
		typing: string;
		leaves: (row: Row) => boolean;
		onchoose: (row: Row) => void;
		onfilter?: (row: Row) => void;
		onremoverecent: (event: Event, remembered: Remembered) => void;
		onclearrecent: (event: Event) => void;
		wide?: boolean;
	}

	let {
		showing,
		typing,
		leaves,
		onchoose,
		onfilter,
		onremoverecent,
		onclearrecent,
		wide = false
	}: Props = $props();

	let popover = $state<HTMLElement | null>(null);
	let shift = $state(0);

	$effect(() => {
		const box = popover;
		if (!box || !wide || typeof ResizeObserver === 'undefined') return;
		const bar = box.closest('header') ?? document.documentElement;
		const place = () => {
			const at = box.getBoundingClientRect();
			const room = bar.getBoundingClientRect();
			const pads = getComputedStyle(bar);
			const start = room.left + (Number.parseFloat(pads.paddingInlineStart) || 0);
			const end = room.right - (Number.parseFloat(pads.paddingInlineEnd) || 0);
			shift = shiftInto(at.left - shift, at.width, start, end);
		};
		const observer = new ResizeObserver(place);
		observer.observe(box);
		addEventListener('resize', place);
		return () => {
			observer.disconnect();
			removeEventListener('resize', place);
		};
	});

	const HEADINGS: Record<Row['kind'], string | null> = {
		text: null,
		more: null,
		filter: 'Filters',
		match: 'In your library',
		recent: 'Recent'
	};

	function filtersBy(row: Row): string | null {
		if (!onfilter || row.kind !== 'match' || row.match.field == null || !leaves(row)) return null;
		return row.match.value;
	}

	function headingAt(index: number): string | null {
		const rows = searchBox.rows;
		const row = rows[index];
		if (row === undefined) return null;
		if (rows[index - 1]?.kind === row.kind) return null;
		return HEADINGS[row.kind];
	}
</script>

{#snippet marked(text: string)}<MarkedText {text} typed={typing} />{/snippet}

{#if showing}
	<div class="popover" transition:fromBar class:wide bind:this={popover} style:--shift="{shift}px">
		<Panel inset="sm" corner="md" elevated="low">
			<Scroller>
				<ul class="hits" id="search-suggestions" role="listbox" aria-label="Suggestions">
					{#each searchBox.rows as row, index (index)}
						{@const kind = rowKind(row)}
						{@const heading = headingAt(index)}
						{#if heading}
							<li class="head section-label" role="presentation">
								<span>{heading}</span>
								{#if heading === 'Recent'}
									<Button tone="quiet" onmousedown={onclearrecent}>Clear</Button>
								{/if}
							</li>
						{/if}
						{@const value = filtersBy(row)}
						<li class:recent={row.kind === 'recent' || value !== null}>
							<button
								type="button"
								id="search-suggestion-{index}"
								role="option"
								tabindex="-1"
								aria-selected={index === searchBox.highlighted}
								class:on={index === searchBox.highlighted}
								class:more={row.kind === 'more'}
								onmousedown={(event) => {
									event.preventDefault();
									onchoose(row);
								}}
							>
								<Tooltip label={kind.name}>
									<Icon name={kind.icon} size={16} label={kind.name} />
								</Tooltip>

								{#if row.kind === 'filter' && onfilter}
									<span class="named">{@render marked(row.filter.label)}</span>
									<span class="value hint">{row.filter.set_from ?? row.filter.hint}</span>
								{:else if row.kind === 'filter'}
									<span class="token">{@render marked(row.filter.label)}</span>
									<span class="value">{row.filter.hint}</span>
									<span class="detail">{@render marked(row.filter.example)}</span>
									{#if row.filter.set_from}<span class="detail">{row.filter.set_from}</span>{/if}
								{:else if row.kind === 'match'}
									<span class="value">{@render marked(row.match.value)}</span>
									{#if row.match.detail}<span class="detail">{row.match.detail}</span>{/if}
									{#if row.match.count !== null && row.match.count !== undefined}
										<span class="count">{counted(row.match.count)}</span>
									{/if}
									{#if leaves(row)}
										<span class="goes" aria-hidden="true">
											<Icon name="arrow_forward" size={16} />
										</span>
									{/if}
								{:else if row.kind === 'more'}
									<span class="value">Show {counted(row.reveals)} more</span>
								{:else if row.kind === 'text'}
									<span class="value">{row.query}</span>
									<span class="detail">Search</span>
								{:else}
									<span class="value">{@render marked(row.remembered.label)}</span>
									{#if leaves(row)}
										<span class="goes" aria-hidden="true">
											<Icon name="arrow_forward" size={16} />
										</span>
									{/if}
								{/if}
							</button>
							{#if value !== null}
								<span class="remove">
									<Tooltip label="Filter by this">
										<Button
											tone="ghost"
											icon="filter_alt"
											tabindex={-1}
											aria-label="Filter by {value}"
											onmousedown={(event: MouseEvent) => {
												event.preventDefault();
												onfilter?.(row);
											}}
										/>
									</Tooltip>
								</span>
							{/if}
							{#if row.kind === 'recent'}
								{@const remembered = row.remembered}
								<span class="remove">
									<Tooltip label="Remove from recent searches">
										<Button
											tone="ghost"
											icon="close"
											tabindex={-1}
											aria-label="Remove {remembered.label} from recent searches"
											onmousedown={(event: MouseEvent) => onremoverecent(event, remembered)}
										/>
									</Tooltip>
								</span>
							{/if}
						</li>
					{/each}
				</ul>
			</Scroller>
		</Panel>
	</div>
{/if}

<style>
	.popover {
		position: absolute;
		z-index: var(--z-popover);
		inset-inline: 0;
		top: calc(100% + var(--space-1));
	}

	.popover.wide {
		inset-inline-end: auto;
		inline-size: max-content;
		min-inline-size: 100%;
		max-inline-size: 100cqi;
		translate: var(--shift) 0;
	}

	.popover :global(.scroll-root) {
		max-block-size: var(--drop-list-cap);
	}

	.popover :global(.scroll-bar) {
		margin-inline-end: var(--space-1);
	}

	.hits {
		margin: 0;
		padding: var(--space-1);
		list-style: none;
	}

	.popover :global(.scroll-root:has(.scroll-bar[data-state='visible']) .hits) {
		padding-inline-end: calc(var(--scroll-bar) + var(--space-1) + var(--space-half));
	}

	.hits li {
		display: block;
	}

	.hits li.recent {
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	.hits li.recent > button {
		flex: 1;
		min-inline-size: 0;
	}

	.remove {
		flex: none;
	}

	.hits li:not(.head) {
		margin-block-end: 3px;
	}

	.hits li:not(.head):last-child {
		margin-block-end: 0;
	}

	.hits li:not(.head) > button {
		background: transparent;
	}

	.head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: var(--space-2) var(--space-2) var(--space-1);
	}

	.head:not(:first-child) {
		margin-block-start: var(--space-2);
		border-block-start: 1px solid var(--sift-line);
	}

	.token {
		flex: none;
		color: var(--sift-accent-text);
		font: var(--text-data);
	}

	.hits li > button.on .token {
		color: inherit;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.hits li:not(.head) > button {
			min-block-size: var(--touch-target);
		}
	}

	.named {
		flex: none;
	}

	.hint {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.hits li:not(.head) > button.more {
		justify-content: center;
		inline-size: fit-content;
		margin-inline: auto;
	}

	.hits li:not(.head) > button.more .value {
		flex: none;
		font: var(--text-label);
	}

	.hits li:not(.head) > button {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		width: 100%;
		padding: var(--space-2);
		border: 0;
		color: var(--foreground);
		font: var(--text-body);
		text-align: start;
		cursor: pointer;
	}

	.hits li:not(.head) > button:hover,
	.hits li:not(.head) > button.on {
		background: var(--sift-surface-4);
		color: var(--sift-ink);
	}

	.hits li:not(.head) > button {
		border-radius: var(--menu-row-radius);
		transition: background-color var(--dur-instant) var(--ease);
	}

	:global(:root[data-motion='reduce']) .hits li:not(.head) > button {
		transition: none;
	}

	.value {
		flex: 1;
		min-width: 0;
		overflow-wrap: anywhere;
	}

	.hits li > button.on :global(.hit),
	.hits li:not(.head) > button:hover :global(.hit) {
		color: inherit;
	}

	.detail,
	.count {
		flex: none;
		color: var(--sift-ink-3);
		font: var(--text-label);
	}

	.detail {
		flex-shrink: 1;
		overflow-wrap: anywhere;
	}

	.goes {
		flex: none;
		display: grid;
		place-items: center;
		margin-inline-start: auto;
		color: var(--sift-ink-3);
	}

	.hits li > button:hover .detail,
	.hits li > button.on .detail,
	.hits li > button:hover .count,
	.hits li > button.on .count {
		color: inherit;
	}
</style>
