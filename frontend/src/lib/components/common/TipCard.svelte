<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'TipCard',
		category: 'surface',
		role: 'the floating card a Guide step and a Notice with a control to point at stand in: beside that control, its arrow on the facing edge; a step pointing at nothing is in the corner below the bar',
		basis: 'own',
		states: ['beside a control', 'in the corner', 'flipped at an edge']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: its Popover places a second way and dismisses on an outside press; a tip
	 * shares tip-place with the Label and stays until it is closed.
	 *
	 * Placed as a Label is (`tip-place`), so all four tips flip and point alike; it moves with any
	 * scroll or resize, settles once an animation ends, and never takes room from the page.
	 */
	import type { Snippet } from 'svelte';

	import { phoneWidth } from './phone-width.svelte';
	import { placeTip, windowRoom, type TipSide } from './tip-place';

	interface Props {
		/** The control it points at; null draws it in the corner, with no arrow. */
		anchor: HTMLElement | null;
		placement?: TipSide;
		/** `dialog` for a Guide step, `status` for a Notice. */
		role: 'dialog' | 'status';
		/** The id of the heading or sentence that names it. */
		labelledby?: string;
		/** A Notice is wider and centred; a Guide step is narrower and reads left to right. */
		kind: 'step' | 'notice';
		children: Snippet;
	}

	let { anchor, placement = 'bottom', role, labelledby, kind, children }: Props = $props();

	let card = $state<HTMLElement | undefined>();
	let x = $state(0);
	let y = $state(0);
	let side = $state<TipSide | null>(null);
	let arrow = $state(0);

	/* On a phone the bar is what a first visit reaches for, so a tip keeps under its foot. */
	function room() {
		const all = windowRoom();
		if (!phoneWidth.yes) return all;
		const foot = document.querySelector('header.topbar')?.getBoundingClientRect().bottom ?? 0;
		return { ...all, ceiling: Math.max(all.ceiling, foot) };
	}

	function place() {
		if (!card || !anchor || !anchor.isConnected) {
			side = null;
			return;
		}
		const at = placeTip(
			anchor.getBoundingClientRect(),
			card.getBoundingClientRect(),
			placement,
			room()
		);
		x = at.x;
		y = at.y;
		side = at.side;
		arrow = at.arrow;
	}

	$effect(() => {
		void anchor;
		place();
		const follow = () => place();
		window.addEventListener('scroll', follow, true);
		window.addEventListener('resize', follow);
		window.addEventListener('transitionend', follow);
		window.addEventListener('animationend', follow);
		return () => {
			window.removeEventListener('scroll', follow, true);
			window.removeEventListener('resize', follow);
			window.removeEventListener('transitionend', follow);
			window.removeEventListener('animationend', follow);
		};
	});

	function portal(node: HTMLElement) {
		const filled = typeof document === 'undefined' ? null : document.fullscreenElement;
		(filled ?? document.body).appendChild(node);
		return { destroy: () => node.remove() };
	}
</script>

<div
	use:portal
	bind:this={card}
	class="card {kind}"
	class:cornered={side === null}
	{role}
	aria-labelledby={labelledby}
	aria-live={role === 'status' ? 'polite' : undefined}
	data-tip-side={side ?? undefined}
	style:left={side === null ? undefined : `${x}px`}
	style:top={side === null ? undefined : `${y}px`}
	style:--tip-arrow="{arrow}px"
>
	{@render children()}
</div>

<style>
	.card {
		position: fixed;
		z-index: var(--z-tip);
		inline-size: var(--tip-card-width);
		max-inline-size: calc(100vw - var(--space-8));
		padding: var(--space-4);
		border-radius: var(--radius-lg);
		background: var(--sift-surface-2);
		border: 1px solid var(--sift-line);
		box-shadow: var(--elev-3);
		color: var(--sift-ink);
		font: var(--text-body);
		animation: rise var(--dur-fast) var(--ease);
	}

	.card.notice {
		inline-size: var(--tip-notice-width);
		text-align: center;
	}

	/* Pointing at nothing: the top end, below the bar, clear of the window's title strip. */
	.card.cornered {
		inset-block-start: calc(var(--window-chrome) + var(--space-16));
		inset-inline-end: var(--space-4);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.card.cornered {
			inset-block-start: calc(var(--topbar-height) + var(--safe-top) + var(--space-2));
		}
	}

	:global(:root[data-motion='reduce']) .card {
		animation: appear var(--dur-instant) var(--ease);
	}
</style>
