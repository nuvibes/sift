<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Tooltip',
		category: 'primitive',
		role: 'the name of a control, shown on hover and on focus, never under a stationary pointer',
		basis: 'own',
		states: ['closed', 'open', 'with a shortcut']
	} satisfies DesignEntry;

	let fingerLast = false;

	let closedLast = false;
	const CLOSES: ReadonlySet<string> = new Set(['Escape', 'Enter', ' ']);
	if (typeof window !== 'undefined') {
		window.addEventListener(
			'pointerdown',
			(event) => (fingerLast = event.pointerType === 'touch'),
			true
		);
		window.addEventListener(
			'keydown',
			(event) => {
				fingerLast = false;
				closedLast = CLOSES.has(event.key);
			},
			true
		);
	}
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: it opens on `pointerenter`, and this one deliberately does not. */
	import { keyAt, keysFor } from '$lib/shell/shortcuts';
	import type { Snippet } from 'svelte';
	import { motion } from '$lib/shell/motion.svelte';
	import { untrack } from 'svelte';
	import { placeTip, windowRoom, type TipSide } from './tip-place';

	interface Props {
		label: string;
		lead?: string;
		wide?: boolean;
		tone?: 'share' | 'restrict' | 'both' | 'hidden';
		placement?: TipSide;
		heading?: string;
		detail?: Snippet;
		stretch?: boolean;
		shrinks?: boolean;
		shortcut?: string;
		shortcutAt?: number;
		staysOnPress?: boolean;
		held?: boolean;
		children: Snippet;
	}

	let {
		label,
		lead,
		tone,
		placement = 'top',
		stretch = false,
		shrinks = false,
		shortcut,
		shortcutAt,
		staysOnPress = false,
		held = false,
		children,
		detail,
		wide = false,
		heading
	}: Props = $props();

	const keys = $derived.by(() => {
		if (!shortcut) return null;
		return shortcutAt === undefined ? keysFor(shortcut) : keyAt(shortcut, shortcutAt);
	});

	let open = $state(false);
	const shown = $derived(open && (label !== '' || detail !== undefined));
	let id = $props.id();

	let wrapEl: HTMLElement;
	let bubbleEl = $state<HTMLElement | undefined>();
	let x = $state(0);
	let y = $state(0);
	let placed = $state(false);
	let away = $state(false);
	let side = $state<TipSide>('top');
	let arrow = $state(0);

	function portal(node: HTMLElement) {
		const filled = typeof document === 'undefined' ? null : document.fullscreenElement;
		(filled ?? document.body).appendChild(node);
		return {
			destroy() {
				node.remove();
			}
		};
	}

	function place() {
		if (!wrapEl || !bubbleEl) return;
		const b = bubbleEl.getBoundingClientRect();
		const at = placeTip(wrapEl.getBoundingClientRect(), b, placement, windowRoom());
		x = at.x;
		y = at.y;
		side = at.side;
		arrow = at.arrow;
		placed = true;
	}

	function watchAway(): () => void {
		away = false;
		if (typeof IntersectionObserver === 'undefined') return () => {};
		const watch = new IntersectionObserver((seen) => {
			away = !seen[seen.length - 1].isIntersecting;
		});
		watch.observe(wrapEl);
		return () => watch.disconnect();
	}

	$effect(() => {
		if (!shown) {
			placed = false;
			return;
		}
		void label;
		void keys;
		place();
		const follow = () => place();
		const escape = (event: KeyboardEvent) => {
			if (event.key === 'Escape' && !held) hide();
		};
		const unwatch = watchAway();
		window.addEventListener('scroll', follow, true);
		window.addEventListener('resize', follow);
		window.addEventListener('keydown', escape);
		return () => {
			unwatch();
			window.removeEventListener('scroll', follow, true);
			window.removeEventListener('resize', follow);
			window.removeEventListener('keydown', escape);
		};
	});

	// quirk: A browser fires pointerenter on an element that appears under a still pointer

	let timer: ReturnType<typeof setTimeout> | undefined;

	function show(delay: number) {
		clearTimeout(timer);
		timer = setTimeout(() => (open = true), motion.duration(delay));
	}

	function hide() {
		clearTimeout(timer);
		open = false;
	}

	$effect(() => {
		const holding = held;
		untrack(() => (holding ? show(0) : hide()));
	});

	function onLeave() {
		if (!held) hide();
	}

	function onPress() {
		if (staysOnPress) return;
		hide();
	}

	function onPointerPress(event: Event) {
		const control = (event.target as HTMLElement | null)?.closest('button, input, textarea');
		if (!control?.matches(':disabled')) onPress();
	}

	let leaving: ReturnType<typeof setTimeout> | undefined;

	function onFocusOut() {
		clearTimeout(leaving);
		leaving = setTimeout(() => {
			if (wrapEl?.contains(document.activeElement)) return;
			hide();
		}, 0);
	}

	function onFocus(event: FocusEvent) {
		if (fingerLast || closedLast) return;
		const target = event.target as HTMLElement | null;
		if (!target?.matches?.(':focus-visible')) return;
		show(0);
	}

	$effect(() => () => {
		clearTimeout(timer);
		clearTimeout(leaving);
	});

	function pressedByKey(event: KeyboardEvent): boolean {
		if (event.key === 'Enter' || event.key === ' ') return true;
		if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return false;
		return !!(event.target as HTMLElement | null)?.closest?.('[aria-haspopup]');
	}

	function onKeydown(event: KeyboardEvent) {
		if (pressedByKey(event)) {
			onPress();
			return;
		}
		if (event.key === 'Escape' && shown) {
			event.stopPropagation();
			hide();
		}
	}
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<span
	class="wrap"
	class:stretch
	class:shrinks
	bind:this={wrapEl}
	onpointermove={(event: PointerEvent) => {
		if (event.pointerType !== 'touch') show(180);
	}}
	onpointerleave={onLeave}
	onfocusin={onFocus}
	onfocusout={onFocusOut}
	onkeydown={onKeydown}
	onpointerdowncapture={onPointerPress}
	onclickcapture={onPointerPress}
>
	<span class="target" aria-describedby={shown ? id : undefined}>
		{@render children()}
	</span>

	{#if shown}
		<span
			{id}
			use:portal
			bind:this={bubbleEl}
			role="tooltip"
			class="bubble"
			class:placed={placed && !away}
			class:hint={heading !== undefined}
			data-tip-side={side}
			style:left="{x}px"
			style:top="{y}px"
			style:--tip-arrow="{arrow}px"
		>
			{#if heading !== undefined}<span class="heading lead" data-tone={tone}>
					{heading}
				</span>{/if}{#if lead}<span class="lead" data-tone={tone}>
					{lead}
				</span>{' '}{/if}{label}{#if keys}<span class="keys">
					{keys}
				</span>{/if}{#if detail}<span class="detail" class:wide class:alone={!label && !lead}>
					{@render detail()}
				</span>{/if}
		</span>
	{/if}
</span>

<style>
	.detail.wide {
		max-inline-size: none;
	}

	.detail {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-1);
		margin-block-start: var(--space-2);
		max-inline-size: 32ch;
	}

	.detail.alone {
		margin-block-start: 0;
	}

	.keys {
		margin-inline-start: var(--space-2);
		color: var(--sift-ink-3);
		font: var(--text-data);
	}

	.wrap {
		position: relative;
		display: inline-flex;
	}

	.target {
		display: inline-flex;
	}

	.wrap.shrinks,
	.wrap.shrinks .target {
		min-inline-size: 0;
	}

	.wrap.shrinks {
		max-inline-size: 100%;
	}

	.wrap.stretch,
	.wrap.stretch .target {
		width: 100%;
	}

	.wrap.stretch {
		display: flex;
	}

	.lead[data-tone='share'] {
		color: var(--sift-ok);
	}

	.lead[data-tone='restrict'] {
		color: var(--sift-bad-text);
	}

	.lead[data-tone='both'] {
		color: var(--sift-warn);
	}

	.lead[data-tone='hidden'] {
		color: var(--sift-ink);
	}

	.bubble {
		position: fixed;
		z-index: var(--z-tooltip);
		width: max-content;
		max-width: min(52ch, calc(100vw - var(--space-8)));
		overflow-wrap: anywhere;
		padding: var(--space-1) var(--space-2);
		border-radius: var(--radius-sm);
		background: var(--sift-surface-2);
		border: 1px solid var(--sift-line);
		box-shadow: var(--elev-2);
		color: var(--sift-ink);
		font: var(--text-label);
		pointer-events: none;
		visibility: hidden;
	}

	.bubble.hint {
		max-width: min(30ch, calc(100vw - var(--space-8)));
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-md);
		color: var(--sift-ink-2);
		overflow-wrap: normal;
	}

	.heading {
		display: block;
		margin-block-end: var(--space-1);
		color: var(--sift-ink);
		font: var(--text-h3);
	}

	.bubble.placed {
		visibility: visible;
		animation: rise var(--dur-fast) var(--ease);
	}

	:global(:root[data-motion='reduce']) .bubble.placed {
		animation: none;
	}
</style>
