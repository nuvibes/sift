<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'SheetHead',
		category: 'surface',
		role: "the head of a phone's sheet: a handle, whose sheet it is, the way back and Close",
		basis: 'composes:Button,Tooltip',
		states: ['default', 'with a way back', 'held']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: it has no such primitive; the sheet itself is the library's or Drawer's. */
	/* The head every sheet from the foot wears. It drags the sheet, and a stroke down it closes it,
	   as Close does. The presses are out of the Tab order, so a sheet still opens with the focus on what it holds. */
	import type { Snippet } from 'svelte';
	import Button from './Button.svelte';
	import PressSize from './PressSize.svelte';
	import { sheetDrag } from './sheet-drag';
	import Tooltip from './Tooltip.svelte';

	interface Props {
		/** Whose sheet it is. */
		title: string;
		onclose: () => void;
		/** Back to the rows this sheet's own rows were opened from. */
		onback?: () => void;
		/** Whether the sheet is open: one on its way out takes no stroke. */
		live?: boolean;
		/** It stays up while its work runs, so there is no Close. */
		held?: boolean;
		/** It opens at half its height where it is tall, and is pulled up for the rest. */
		half?: boolean;
		/** The title as a heading, for a sheet named by one; else the sheet carries its own name. */
		heading?: Snippet;
	}

	let {
		title,
		onclose,
		onback,
		live = true,
		held = false,
		half = false,
		heading
	}: Props = $props();
</script>

<div
	class="menu-sheet-head"
	{@attach sheetDrag(() => ({ live: live && !held, half, close: () => onclose() }))}
>
	<span class="handle" aria-hidden="true"></span>
	<PressSize size={undefined}>
		{#if onback}
			<Tooltip label="Back">
				<Button tone="ghost" icon="arrow_back" aria-label="Back" tabindex={-1} onclick={onback} />
			</Tooltip>
		{/if}
		<div class="whose">
			{#if heading}{@render heading()}{:else}<p aria-hidden="true">{title}</p>{/if}
		</div>
		{#if !held}
			<Tooltip label="Close">
				<Button tone="ghost" icon="close" aria-label="Close" tabindex={-1} onclick={onclose} />
			</Tooltip>
		{/if}
	</PressSize>
</div>

<style>
	/* The head drags the sheet, and leaves the finger to script. */
	.menu-sheet-head {
		position: relative;
		display: flex;
		align-items: center;
		gap: var(--space-1);
		min-block-size: var(--touch-target);
		padding-block-start: var(--space-3);
		touch-action: none;
	}

	/* At half its height the whole sheet is dragged, and what it holds scrolls once it is up. */
	:global([data-sheet-at='half'] *) {
		touch-action: pan-x;
	}

	:global([data-sheet-at='half'] [data-scroll-area-viewport]) {
		overflow-y: hidden !important;
	}

	.handle {
		position: absolute;
		inset-block-start: 0;
		inset-inline: 0;
		margin-inline: auto;
		inline-size: var(--space-8);
		block-size: var(--space-1);
		border-radius: var(--radius-full);
		background: var(--sift-ink-3);
	}

	.whose {
		flex: 1;
		min-inline-size: 0;
		padding-inline-start: var(--space-2);
		overflow-wrap: anywhere;
	}

	p {
		margin: 0;
		font: var(--text-label);
		color: var(--sift-ink-3);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
</style>
