<script lang="ts">
	import { untrack, type Component, type Snippet } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Drawer from '$lib/components/common/Drawer.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { sortIcon } from '$lib/grid/sort-state.svelte';
	import { FILTERS_PANEL, screenBar, type SortChoice } from './screen-bar.svelte';

	interface Props {
		showing: string | null;
		panel: { content: Component<Record<string, never>> } | null;
		facets: Snippet;
		filterable: boolean;
		sheetOpen: boolean;
		inFacet?: boolean;
		count?: string | null;
		onclear?: () => void;
		orders: SortChoice[];
		order: string | undefined;
		onsort: (order: string) => void;
	}

	let {
		showing,
		panel,
		facets,
		filterable,
		sheetOpen,
		inFacet = false,
		count = null,
		onclear,
		orders,
		order,
		onsort
	}: Props = $props();

	const sortId = $props.id();

	let lastShown = $state<string | null>(null);
	let clearing: ReturnType<typeof setTimeout> | null = null;

	$effect(() => {
		const now = showing;
		untrack(() => {
			if (now !== null) {
				if (clearing !== null) {
					clearTimeout(clearing);
					clearing = null;
				}
				lastShown = now;
				return;
			}
			if (lastShown === null || clearing !== null) return;
			clearing = setTimeout(() => {
				clearing = null;
				lastShown = null;
			}, 220);
		});
	});

	let sheetHeld = $state(false);
	let sheetLetGo: ReturnType<typeof setTimeout> | null = null;

	$effect(() => {
		const now = sheetOpen;
		untrack(() => {
			if (sheetLetGo !== null) {
				clearTimeout(sheetLetGo);
				sheetLetGo = null;
			}
			if (now) {
				sheetHeld = true;
				return;
			}
			if (!sheetHeld) return;
			sheetLetGo = setTimeout(() => {
				sheetLetGo = null;
				sheetHeld = false;
			}, 220);
		});
	});

	let heldAt = $state<number | null>(null);

	function keepsItsShape(slot: HTMLElement) {
		const grow = (height: number) => {
			if (!screenBar.shapeHeld) return;
			if (heldAt === null || height > heldAt) heldAt = height;
		};
		$effect(() => {
			if (!screenBar.shapeHeld) {
				heldAt = null;
				return;
			}
			untrack(() => grow(slot.offsetHeight));
		});
		const watch = new ResizeObserver((entries) => {
			for (const entry of entries) {
				grow(entry.borderBoxSize?.[0]?.blockSize ?? slot.offsetHeight);
			}
		});
		watch.observe(slot);
		return () => watch.disconnect();
	}
</script>

<div
	class="drawer"
	class:down={showing !== null}
	aria-hidden={showing === null}
	onmouseenter={() => screenBar.stillHere()}
	onmouseleave={() => screenBar.leaving()}
>
	<div class="held">
		<Scroller>
			<div
				class="panel-slot"
				{@attach keepsItsShape}
				style:min-block-size={heldAt === null ? null : `${heldAt}px`}
			>
				{#if lastShown === FILTERS_PANEL}
					{@render facets()}
				{:else if panel}
					{@const Panel = panel.content}
					<Panel />
				{/if}
			</div>
		</Scroller>
	</div>
</div>

{#if phoneWidth.yes}
	{#snippet foot()}
		<div class="sheet-foot">
			{#if onclear}<Button tone="secondary" onclick={onclear}>Clear all</Button>{/if}
			<Button tone="primary" onclick={() => screenBar.close()}>
				{count === null ? 'Counting\u2026' : `Show ${count}`}
			</Button>
		</div>
	{/snippet}
	<Drawer
		side="bottom"
		label="Filter and sort"
		open={sheetOpen}
		onclose={() => screenBar.close()}
		footer={filterable ? foot : undefined}
	>
		<div class="phone-sheet">
			{#if orders.length > 0 && !inFacet}
				<div class="sort-row">
					<label for={sortId}>Sort by</label>
					<Select
						id={sortId}
						value={order}
						options={orders}
						label="Sort by"
						onValueChange={(next) => onsort(next)}
						onAction={(next) => onsort(next)}
					>
						{#snippet preview(option)}
							{@const mark = sortIcon(option.value)}
							{#if mark}<Icon name={mark} size={16} />{/if}
						{/snippet}
					</Select>
				</div>
			{/if}
			{#if filterable && (sheetOpen || sheetHeld)}
				{@render facets()}
			{/if}
		</div>
	</Drawer>
{/if}

<style>
	.panel-slot {
		--bar-panel-inset: var(--space-6);
		padding-block-start: var(--space-2);
	}

	.drawer {
		position: absolute;
		inset-inline: 0;
		inset-block-start: 100%;
		z-index: var(--z-bar-panel);
		display: grid;
		grid-template-rows: 0fr;
		max-block-size: var(--panel-room, none);
		transition: grid-template-rows var(--dur-base) var(--ease);
	}

	.drawer.down {
		grid-template-rows: 1fr;
	}

	.held {
		overflow: hidden;
		min-block-size: 0;
	}

	.drawer[aria-hidden='true'] .held {
		visibility: hidden;
	}

	.drawer.down .held {
		visibility: visible;
		transition: translate var(--dur-slow) var(--ease-spring);
	}

	.held {
		translate: 0 calc(var(--space-6) * -1);
	}

	.drawer.down .held {
		translate: 0 0;
	}

	.drawer[aria-hidden='true'] .held {
		transition:
			visibility var(--dur-base) linear,
			translate var(--dur-base) var(--ease);
	}

	:global(:root[data-motion='reduce']) .held {
		translate: none;
	}

	.phone-sheet {
		--bar-panel-inset: 0px;
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: var(--space-4);
	}

	.sort-row {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr);
		align-items: center;
		gap: var(--space-4);
		padding-inline-start: var(--space-2);
		font: var(--text-body);
	}

	.sheet-foot {
		display: flex;
		flex: 1;
		gap: var(--space-2);
	}

	.sheet-foot > :global(:last-child) {
		flex: 1;
	}
</style>
