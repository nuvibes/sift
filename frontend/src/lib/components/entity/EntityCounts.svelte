<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	/* WHY NOT BITS-UI: a row of links, each a glyph and a number with the app's own Tooltip on it. */
	import Icon from '$lib/components/Icon.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import {
		cellFigure,
		cellSaid,
		fitCells,
		type CountCell,
		type FittedCells
	} from './entity-counts';

	interface Props {
		name: string;
		cells: readonly CountCell[];
		fold?: string;
		worded?: boolean;
	}

	let { name, cells, fold, worded = false }: Props = $props();

	const pressed = $derived(fold === undefined || !phoneWidth.yes);

	const NOTHING = '—';

	let row = $state<HTMLElement | null>(null);
	let fitted = $state<FittedCells | null>(null);

	$effect(() => {
		const nav = row;
		const all = cells;
		if (fold === undefined || !nav) return;
		let last = '';
		const measure = (): void => {
			const widthOf = (id: string): number =>
				nav.querySelector<HTMLElement>(`[data-cell="${id}"]`)?.getBoundingClientRect().width ?? 0;
			const plus =
				nav.querySelector<HTMLElement>('[data-more]')?.getBoundingClientRect().width ?? 0;
			const gap = Number.parseFloat(getComputedStyle(nav).columnGap) || 0;
			const next = fitCells(
				all.map((one) => ({ id: one.id, width: widthOf(one.id) })),
				nav.clientWidth,
				gap,
				plus
			);
			const key = `${next.shown.join()}|${next.folded.join()}`;
			if (key !== last) {
				last = key;
				fitted = next;
			}
		};
		measure();
		const watch = new ResizeObserver(measure);
		watch.observe(nav);
		for (const one of nav.querySelectorAll('[data-cell], [data-more]')) watch.observe(one);
		return () => watch.disconnect();
	});

	const answer = $derived(fold === undefined ? null : fitted);
	const standing = (id: string): boolean => answer === null || answer.shown.includes(id);
	const folded = $derived(
		answer === null ? [] : cells.filter((one) => answer?.folded.includes(one.id))
	);
	const holds = $derived(folded.map((one) => `${one.label}: ${one.count ?? NOTHING}`).join(', '));
	const more = $derived(Math.max(folded.length, 1));
</script>

<nav
	class="counts"
	class:fitted={fold !== undefined}
	aria-label="What {name} is on"
	bind:this={row}
>
	<span class="strut" aria-hidden="true"></span>
	{#each cells as cell (cell.id)}
		<span class="cell" class:aside={!standing(cell.id)} data-cell={cell.id}>
			<Tooltip label={cell.label}>
				<svelte:element
					this={pressed ? 'a' : 'span'}
					class="count"
					href={pressed ? cell.href : undefined}
					role={pressed ? undefined : 'img'}
					aria-label={worded
						? (cellSaid(cell) ?? `${cell.label}: not known`)
						: `${cell.label}: ${cellFigure(cell) ?? 'not known'}`}
				>
					<Icon name={cell.icon} size={16} />
					<span class="figure">
						{worded
							? (cellSaid(cell) ?? `${cell.label} ${NOTHING}`)
							: (cellFigure(cell) ?? NOTHING)}
					</span>
				</svelte:element>
			</Tooltip>
		</span>
	{/each}
	{#if fold !== undefined}
		<span class="cell" class:aside={folded.length === 0} data-more>
			<Tooltip label={holds || name}>
				<svelte:element
					this={pressed ? 'a' : 'span'}
					class="count"
					href={pressed ? fold : undefined}
					role={pressed ? undefined : 'img'}
					aria-label={holds ? `+${counted(more)} more: ${holds}` : `+${counted(more)} more`}
				>
					<span class="figure">+{counted(more)}</span>
				</svelte:element>
			</Tooltip>
		</span>
	{/if}
</nav>

<style>
	.counts {
		position: relative;
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-1);
		margin-inline-start: calc(-1 * var(--space-2));
	}

	.counts.fitted {
		flex-wrap: nowrap;
	}

	.strut {
		flex: none;
		inline-size: 0;
		block-size: calc(1lh + 2 * var(--space-1));
		margin-inline-end: calc(-1 * var(--space-1));
		font: var(--text-data);
	}

	.cell {
		flex: none;
	}

	.cell.aside {
		position: absolute;
		inset-block-start: 0;
		inset-inline-start: 0;
		visibility: hidden;
		pointer-events: none;
	}

	.count {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		padding: var(--space-1) var(--space-2);
		border-radius: var(--radius-md);
		color: var(--sift-ink-2);
		text-decoration: none;
		transition: background var(--dur-instant) var(--ease);
	}

	.count:hover {
		background: var(--sift-surface-4);
		color: var(--sift-ink);
	}

	.count:focus-visible {
		box-shadow: var(--focus-ring);
	}

	.figure {
		font: var(--text-data);
	}
</style>
