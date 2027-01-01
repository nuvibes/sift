<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Drawer',
		category: 'surface',
		role: 'a sheet that slides in from the right edge or the bottom and stays while the page is used',
		basis: 'composes:PageShield,Scroller',
		states: ['right', 'bottom', 'beside the page', 'shut']
	} satisfies DesignEntry;

	export type DrawerSide = 'right' | 'bottom';
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: the library's Dialog is modal and traps focus, and the drawer's reason to exist is a sheet that stays open while the page beside it is used. */
	import type { Snippet } from 'svelte';
	import PageShield from './PageShield.svelte';
	import Scroller from './Scroller.svelte';
	import { phoneWidth } from './phone-width.svelte';
	import { strokes } from '$lib/components/player/swipe';
	import SheetHead from './SheetHead.svelte';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';
	import { answerEscape } from '$lib/shell/layers';
	import { dialogs } from '$lib/tips/dialogs.svelte';

	interface Props {
		open?: boolean;
		side?: DrawerSide;
		label: string;
		beside?: boolean;
		onclose?: () => void;
		children: Snippet;
		footer?: Snippet;
	}

	let {
		open = $bindable(false),
		side = 'right',
		label,
		beside = false,
		onclose,
		children,
		footer
	}: Props = $props();

	let sheet = $state<HTMLElement | null>(null);
	let shield = $state<HTMLElement | null>(null);

	const edge = $derived(beside && side === 'right' && phoneWidth.yes ? 'bottom' : side);

	const sheeted = $derived(phoneWidth.yes && edge === 'bottom' && !beside);

	const half = $derived(
		sheeted && open && sheet !== null && heightOf(sheet) === heightOf(document.documentElement)
	);

	function heightOf(node: Element): string {
		return getComputedStyle(node).getPropertyValue('--drawer-height');
	}

	function close(): void {
		open = false;
		onclose?.();
	}

	closesOnBack({ open: () => open && !beside, close });

	$effect(() => {
		if (!open || !beside || edge !== 'right' || !sheet) return;
		const root = document.documentElement;
		const target = sheet;
		const measure = () =>
			root.style.setProperty('--drawer-beside', `${target.getBoundingClientRect().width}px`);
		measure();
		const watch = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
		watch?.observe(target);
		return () => {
			watch?.disconnect();
			root.style.removeProperty('--drawer-beside');
		};
	});

	$effect(() => (open && !beside && sheet ? dialogs.drawerOpened(sheet) : undefined));

	$effect(() => {
		if (!open || beside) return;
		const press = (event: PointerEvent) => {
			if (event.target instanceof Node && shield?.contains(event.target)) close();
		};
		window.addEventListener('pointerdown', press, true);
		const stop = answerEscape(close);
		return () => {
			window.removeEventListener('pointerdown', press, true);
			stop();
		};
	});
</script>

{#if !beside}
	<div class="under" bind:this={shield}><PageShield up={open} layer="drawer" /></div>
{/if}

<aside
	bind:this={sheet}
	class="drawer"
	data-side={edge}
	class:open
	class:beside
	class:sheeted
	aria-label={label}
	aria-hidden={!open}
	inert={!open}
>
	{#if sheeted}
		<SheetHead title={label} live={open} {half} onclose={close} {heading} />
	{:else}
		{@render heading()}
	{/if}
	<div class="body"><Scroller fill>{@render children()}</Scroller></div>
	{#if footer}
		<div class="foot">{@render footer()}</div>
	{/if}
</aside>

{#snippet heading()}
	<h2
		class="head"
		{@attach strokes(() => ({
			live: open && edge === 'bottom' && !beside && !sheeted,
			on: { down: close }
		}))}
	>
		{label}
	</h2>
{/snippet}

<style>
	.under {
		display: contents;
	}

	.drawer {
		--drawer-top: calc(var(--window-chrome) + var(--topbar-height) + var(--safe-top));
		position: fixed;
		z-index: var(--z-drawer);
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		padding: var(--space-4);
		background: var(--sift-surface-2);
		box-shadow: var(--elev-3);
		visibility: hidden;
		transition:
			transform var(--dur-fast) var(--ease-in),
			visibility var(--dur-fast) linear;
	}

	.drawer.beside {
		z-index: var(--z-popover);
	}

	.drawer[data-side='right'] {
		inset-block: var(--drawer-top) 0;
		inset-inline-end: 0;
		inline-size: min(var(--drawer-width), 100%);
		border-start-start-radius: var(--radius-xl);
		border-end-start-radius: var(--radius-xl);
		transform: translateX(100%);
	}

	.drawer[data-side='bottom'] {
		inset-inline: 0;
		inset-block-end: 0;
		block-size: min(var(--drawer-height), 100% - var(--safe-top));
		padding-block-end: calc(var(--space-4) + var(--safe-bottom));
		padding-inline: calc(var(--space-4) + var(--safe-left)) calc(var(--space-4) + var(--safe-right));
		border-start-start-radius: var(--radius-xl);
		border-start-end-radius: var(--radius-xl);
		transform: translateY(100%);
	}

	.drawer.open {
		visibility: visible;
		transform: none;
		transition:
			transform var(--dur-base) var(--ease),
			visibility var(--dur-base) linear;
	}

	:global(:root[data-motion='reduce']) .drawer {
		opacity: 0;
		transform: none;
		transition:
			opacity var(--dur-fast) var(--ease-in),
			visibility var(--dur-fast) linear;
	}

	:global(:root[data-motion='reduce']) .drawer.open {
		opacity: 1;
		transition:
			opacity var(--dur-base) var(--ease),
			visibility var(--dur-base) linear;
	}

	.head {
		margin: 0;
		font: var(--text-h2);
		color: var(--sift-ink);
		overflow-wrap: anywhere;
	}

	.drawer[data-side='bottom'] .head {
		display: flex;
		align-items: center;
		min-block-size: var(--touch-target);
		touch-action: none;
	}

	.body {
		display: flex;
		flex: 1;
		flex-direction: column;
		min-block-size: 0;
	}

	.sheeted .body {
		margin-inline-end: calc(-1 * var(--space-3));
	}

	.sheeted .body > :global(.scroll-root > [data-scroll-area-viewport]) {
		padding-inline-end: var(--space-3);
	}

	.body :global([data-scroll-area-viewport]) {
		overscroll-behavior: contain;
	}

	.foot {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-2);
	}
</style>
