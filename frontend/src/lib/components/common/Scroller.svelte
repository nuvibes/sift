<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Scroller',
		category: 'surface',
		role: 'the one scrolling region, with the one scrollbar',
		basis: 'bits-ui:ScrollArea',
		states: ['default', 'with arrows']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import { ScrollArea } from 'bits-ui';
	import Icon from '$lib/components/Icon.svelte';
	import { nudgeDelay } from './scroll-nudge';

	const LINE_HEIGHT = 24;

	const NEW_GESTURE_AFTER_MS = 250;

	interface Props {
		children: Snippet;
		visibility?: 'auto' | 'hover' | 'scroll' | 'always';
		horizontal?: boolean;
		fill?: boolean;
		viewportClass?: string;
		onviewport?: (element: HTMLElement) => void;
		arrows?: boolean;
	}

	let {
		children,
		visibility = 'auto',
		horizontal = false,
		fill = false,
		viewportClass,
		onviewport,
		arrows = false
	}: Props = $props();

	let viewport = $state<HTMLElement | null>(null);

	let canUp = $state(false);
	let canDown = $state(false);

	const AT_THE_END = 0.5;

	function measure(): void {
		const box = viewport;
		if (box === null) return;
		canUp = box.scrollTop > AT_THE_END;
		canDown = box.scrollTop < box.scrollHeight - box.clientHeight - AT_THE_END;
	}

	function oneRow(box: HTMLElement): number {
		const row = box.querySelector<HTMLElement>('[role="option"], [role="menuitem"]');
		return row?.offsetHeight || LINE_HEIGHT;
	}

	let held: ReturnType<typeof setTimeout> | null = null;

	function stopNudging(): void {
		if (held !== null) clearTimeout(held);
		held = null;
	}

	function nudge(way: -1 | 1): void {
		stopNudging();
		let tick = 0;
		const step = () => {
			const box = viewport;
			if (box === null) return;
			box.scrollTop += way * oneRow(box);
			measure();
			if (way < 0 ? !canUp : !canDown) return;
			held = setTimeout(step, nudgeDelay(tick++));
		};
		step();
	}

	$effect(() => {
		const box = viewport;
		if (box === null || !arrows) return;
		measure();
		const again = () => measure();
		box.addEventListener('scroll', again, { passive: true });
		const watching = new ResizeObserver(again);
		watching.observe(box);
		const inside = box.firstElementChild;
		if (inside !== null) watching.observe(inside);
		return () => {
			box.removeEventListener('scroll', again);
			watching.disconnect();
			stopNudging();
		};
	});

	$effect(() => {
		if (viewport) onviewport?.(viewport);
	});

	$effect(() => {
		const box = viewport;
		if (box === null || !horizontal) return;

		let lastTurnAt = 0;
		let holding = false;

		function sideways(event: WheelEvent) {
			if (box === null) return;
			if (event.deltaX !== 0 || event.deltaY === 0) return;
			if (box.scrollHeight - box.clientHeight > 1) return;

			if (event.timeStamp - lastTurnAt > NEW_GESTURE_AFTER_MS) holding = false;
			lastTurnAt = event.timeStamp;

			const by = wheelPixels(event, box.clientWidth);
			const furthest = box.scrollWidth - box.clientWidth;
			const spent = by > 0 ? box.scrollLeft >= furthest - 1 : box.scrollLeft <= 0;
			if (spent) {
				if (holding) event.preventDefault();
				return;
			}

			event.preventDefault();
			holding = true;
			box.scrollLeft += by;
		}

		box.addEventListener('wheel', sideways, { passive: false });
		return () => box.removeEventListener('wheel', sideways);
	});

	function wheelPixels(event: WheelEvent, across: number): number {
		if (event.deltaMode === 1) return event.deltaY * LINE_HEIGHT;
		if (event.deltaMode === 2) return event.deltaY * across;
		return event.deltaY;
	}
</script>

<ScrollArea.Root type={visibility} class={fill ? 'scroll-root fills' : 'scroll-root'}>
	{#if arrows && canUp}
		<button
			type="button"
			class="scroll-nudge"
			tabindex="-1"
			aria-hidden="true"
			onpointerenter={() => nudge(-1)}
			onpointerleave={stopNudging}
			onpointerdown={() => nudge(-1)}
			onpointerup={stopNudging}
		>
			<Icon name="expand_less" size={16} />
		</button>
	{/if}

	<ScrollArea.Viewport bind:ref={viewport} class={viewportClass}>
		{@render children()}
	</ScrollArea.Viewport>

	{#if arrows && canDown}
		<button
			type="button"
			class="scroll-nudge"
			tabindex="-1"
			aria-hidden="true"
			onpointerenter={() => nudge(1)}
			onpointerleave={stopNudging}
			onpointerdown={() => nudge(1)}
			onpointerup={stopNudging}
		>
			<Icon name="expand_more" size={16} />
		</button>
	{/if}

	<ScrollArea.Scrollbar orientation="vertical" class="scroll-bar vertical">
		<ScrollArea.Thumb class="scroll-thumb" />
	</ScrollArea.Scrollbar>

	{#if horizontal}
		<ScrollArea.Scrollbar orientation="horizontal" class="scroll-bar horizontal">
			<ScrollArea.Thumb class="scroll-thumb" />
		</ScrollArea.Scrollbar>
		<ScrollArea.Corner />
	{/if}
</ScrollArea.Root>

<style>
	:global(.scroll-root) {
		position: relative;
		overflow: clip;
		min-inline-size: 0;
		display: flex;
		flex-direction: column;
		block-size: 100%;
		min-block-size: 0;
	}

	:global(.scroll-root > [data-scroll-area-viewport]) {
		flex: 1 1 auto;
		block-size: 100%;
		min-block-size: 0;
		overscroll-behavior-y: contain;
	}

	:global([data-scroll-area-viewport] [data-scroll-area-viewport]) {
		overscroll-behavior-y: auto;
	}

	:global(.scroll-nudge) {
		display: flex;
		flex: none;
		align-items: center;
		justify-content: center;
		padding-block: var(--space-1);
		padding-inline: 0;
		border: 0;
		border-radius: var(--menu-row-radius);
		background: transparent;
		color: var(--sift-ink-3);
		cursor: default;
		transition:
			background var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease);
	}

	:global(.scroll-nudge:hover) {
		background: var(--menu-row-highlight);
		color: var(--sift-ink);
	}

	:global(.scroll-root.fills > [data-scroll-area-viewport] > [data-scroll-area-content]) {
		display: flex;
		flex-direction: column;
		min-block-size: 100%;
	}

	:global(.scroll-bar) {
		display: flex;
		touch-action: none;
		user-select: none;
		padding: var(--space-half);
		background: transparent;
		opacity: 0;
		transition: opacity var(--dur-base) var(--ease);
	}

	:global(.scroll-bar[data-state='visible']) {
		opacity: 1;
	}

	:global(.scroll-bar.vertical) {
		inline-size: var(--scroll-bar);
		border-inline-start: 1px solid transparent;
	}

	:global(.scroll-bar.horizontal) {
		flex-direction: column;
		block-size: var(--scroll-bar);
		border-block-start: 1px solid transparent;
	}

	:global(.scroll-thumb) {
		flex: 1;
		border-radius: var(--radius-full);
		background: var(--sift-surface-4);
		transition: background var(--dur-instant) var(--ease);
		position: relative;
	}

	:global(.scroll-thumb)::before {
		content: '';
		position: absolute;
		inset: -6px;
	}

	:global(.scroll-thumb:hover) {
		background: var(--sift-line-strong);
	}

	:global(:root[data-motion='reduce']) :global(.scroll-bar) {
		transition: none;
	}
</style>
