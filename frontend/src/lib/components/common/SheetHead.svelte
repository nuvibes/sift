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
	import type { Snippet } from 'svelte';
	import Button from './Button.svelte';
	import PressSize from './PressSize.svelte';
	import { sheetDrag } from './sheet-drag';
	import Tooltip from './Tooltip.svelte';

	interface Props {
		title: string;
		onclose: () => void;
		onback?: () => void;
		live?: boolean;
		held?: boolean;
		half?: boolean;
		inMenu?: boolean;
		heading?: Snippet;
	}

	let {
		title,
		onclose,
		onback,
		live = true,
		held = false,
		half = false,
		inMenu = false,
		heading
	}: Props = $props();

	const role = $derived(inMenu ? 'menuitem' : undefined);
</script>

<div
	class="menu-sheet-head"
	{@attach sheetDrag(() => ({ live: live && !held, half, close: () => onclose() }))}
>
	<span class="handle" aria-hidden="true"></span>
	<PressSize size={undefined}>
		{#if onback}
			<Tooltip label="Back">
				<Button
					tone="ghost"
					icon="arrow_back"
					aria-label="Back"
					{role}
					tabindex={-1}
					onclick={onback}
				/>
			</Tooltip>
		{/if}
		<div class="whose">
			{#if heading}{@render heading()}{:else}<p aria-hidden="true">{title}</p>{/if}
		</div>
		{#if !held}
			<Tooltip label="Close">
				<Button
					tone="ghost"
					icon="close"
					aria-label="Close"
					{role}
					tabindex={-1}
					onclick={onclose}
				/>
			</Tooltip>
		{/if}
	</PressSize>
</div>

<style>
	.menu-sheet-head {
		position: relative;
		display: flex;
		align-items: center;
		gap: var(--space-1);
		min-block-size: var(--touch-target);
		padding-block-start: var(--space-3);
		touch-action: none;
	}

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
