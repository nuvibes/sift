<script lang="ts">
	import type { Snippet } from 'svelte';
	import { onMount } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import { dragOut } from '$lib/capture/copy-out';
	import { setStage } from './stage.svelte';
	import { enterFullscreen } from './fullscreen';
	import { screenChanges } from './motion';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';

	interface Props {
		media: Snippet;
		notice?: Snippet;
		asset?: { id: string; filename: string };
	}

	let { media, notice, asset }: Props = $props();

	const IDLE_MS = 2500;
	const PHONE_IDLE_MS = 3000;

	const NOTICE_IDLE_MS = 5000;

	let stage = $state<HTMLElement | null>(null);
	let isFullscreen = $state(false);
	let filling = $state(false);
	let controlsUp = $state(true);
	let alone = $state(false);
	let idleTimer: ReturnType<typeof setTimeout> | null = null;
	let noticeUp = $state(true);
	let noticeTimer: ReturnType<typeof setTimeout> | null = null;
	let hoverCapable = false;
	let playing = false;
	let kept = false;

	function wake() {
		if (leftTimer) clearTimeout(leftTimer);
		leftTimer = null;
		pointed = true;
		alone = false;
		controlsUp = true;
		noticeUp = true;
		if (idleTimer) clearTimeout(idleTimer);
		if (noticeTimer) clearTimeout(noticeTimer);
		if (kept) return;
		if (!(isFullscreen || filling) && !hoverCapable && !(phoneWidth.yes && playing)) return;
		idleTimer = setTimeout(() => (controlsUp = false), phoneWidth.yes ? PHONE_IDLE_MS : IDLE_MS);
		noticeTimer = setTimeout(() => (noticeUp = false), NOTICE_IDLE_MS);
	}

	function moved(event: PointerEvent) {
		if (!(phoneWidth.yes && event.pointerType === 'touch')) wake();
	}

	function aside() {
		if (!controlsUp) return wake();
		if (idleTimer) clearTimeout(idleTimer);
		if (noticeTimer) clearTimeout(noticeTimer);
		alone = true;
		controlsUp = false;
		noticeUp = false;
	}

	function plays(on: boolean) {
		playing = on;
		if (phoneWidth.yes) wake();
	}

	const LEFT_MS = 1000;

	let leftTimer: ReturnType<typeof setTimeout> | null = null;

	let pointed = $state(false);

	function left(event?: PointerEvent) {
		if (event?.pointerType === 'touch' && (phoneWidth.yes || !(isFullscreen || filling))) return;
		if (kept) return;
		if (idleTimer) clearTimeout(idleTimer);
		if (leftTimer) clearTimeout(leftTimer);
		leftTimer = setTimeout(() => {
			pointed = false;
			controlsUp = false;
			noticeUp = false;
		}, LEFT_MS);
	}

	function hold(event?: PointerEvent) {
		event?.stopPropagation();
		if (leftTimer) clearTimeout(leftTimer);
		leftTimer = null;
		pointed = true;
		controlsUp = true;
		noticeUp = true;
		if (idleTimer) clearTimeout(idleTimer);
		if (noticeTimer) clearTimeout(noticeTimer);
	}

	function keep(up: boolean) {
		kept = up;
		if (up) hold();
		else if (controlsUp) wake();
	}

	function toggleFullscreen() {
		if (filling) {
			filling = false;
			wake();
			return;
		}
		if (document.fullscreenElement) {
			void document.exitFullscreen?.();
			return;
		}
		if (stage && !enterFullscreen(stage)) {
			filling = true;
			wake();
		}
	}

	setStage({
		get element() {
			return stage;
		},
		get isFullscreen() {
			return isFullscreen || filling;
		},
		get showing() {
			return controlsUp;
		},
		toggleFullscreen,
		wake,
		hold,
		plays,
		get alone() {
			return alone;
		},
		aside,
		keep
	});

	onMount(() => {
		hoverCapable = window.matchMedia?.('(hover: hover)')?.matches ?? false;
		const onFullscreen = () => {
			isFullscreen = document.fullscreenElement === stage;
			wake();
		};
		document.addEventListener('fullscreenchange', onFullscreen);
		return () => {
			document.removeEventListener('fullscreenchange', onFullscreen);
			if (idleTimer) clearTimeout(idleTimer);
		};
	});
</script>

<div
	class="stage"
	class:fullscreen={isFullscreen || filling}
	class:filling
	class:resting={!controlsUp}
	data-alone={alone ? '' : undefined}
	class:pointed
	bind:this={stage}
	use:screenChanges={{ key: filling }}
	onpointermove={moved}
	onpointerenter={moved}
	onpointerleave={left}
	ondragstart={(event) => {
		if (asset) dragOut(event, asset);
	}}
	role="group"
	aria-label="Viewer"
>
	{@render media()}

	{#if notice}
		<div
			class="notice"
			class:up={noticeUp}
			onpointerenter={hold}
			onpointermove={hold}
			onpointerleave={wake}
			role="status"
		>
			{@render notice()}
		</div>
	{/if}
</div>

<style>
	.stage {
		position: relative;
		block-size: var(--stage-height, min(60vh, 520px));
		background: var(--sift-bg);
		--frame-corner: var(--stage-radius, var(--radius-xl));
		border-radius: var(--frame-corner);
		overflow: hidden;
		/* quirk: Chromium lets a backdrop filter escape overflow: hidden */
		clip-path: inset(0 round var(--frame-corner));
	}

	.stage.filling {
		position: fixed;
		inset: 0;
		z-index: var(--z-bar);
		block-size: auto;
		border-radius: 0;
		clip-path: none;
	}

	.stage :global(:is(video, img, canvas)) {
		inline-size: 100%;
		block-size: 100%;
		object-fit: contain;
		background: var(--sift-bg);
	}

	.stage :global(.player-bar) {
		position: absolute;
		inset: auto 0 0 0;
		z-index: 3;
	}

	.stage :global(.player-edge) {
		position: absolute;
		inset: 0;
		z-index: 3;
		pointer-events: none;
	}

	.stage :global(.player-edge) > :global(*) {
		pointer-events: auto;
	}

	.stage :global(.player-progress) {
		position: absolute;
		inset-block-end: 0;
		z-index: 2;
		opacity: 1;
		transition: opacity var(--dur-fast) var(--ease);
	}

	.stage:fullscreen:not(.resting) :global(.player-progress),
	.stage.fullscreen:not(.resting) :global(.player-progress) {
		opacity: 0;
	}

	@media (hover: hover) {
		.stage:not(.fullscreen):not(.resting).pointed :global(.player-progress),
		.stage:not(.fullscreen):has(:focus-visible) :global(.player-progress) {
			opacity: 0;
		}
	}

	@media (hover: none) {
		.stage:not(.fullscreen):not(.resting) :global(.player-progress) {
			opacity: 0;
		}
	}

	.stage :global(.still-control) {
		position: absolute;
		inset: auto var(--space-3) var(--space-3) auto;
		z-index: 3;
		opacity: 0;
		transition: opacity var(--dur-fast) var(--ease);
	}

	.notice {
		position: absolute;
		inset-block-start: var(--space-5);
		inset-inline-end: var(--space-5);
		z-index: 2;
		opacity: 0;
		pointer-events: none;
		transition: opacity var(--dur-fast) var(--ease);
	}

	.notice.up {
		opacity: 1;
		pointer-events: auto;
	}

	.stage.pointed :global(.still-control),
	.stage:has(:focus-visible) :global(.still-control) {
		opacity: 1;
	}

	@media (hover: hover) {
		.stage:not(.fullscreen) :global(.player-bar) {
			opacity: 0;
			pointer-events: none;
		}

		.stage:not(.fullscreen) :global(.player-edge) {
			opacity: 0;
		}

		.stage:not(.fullscreen) :global(.player-edge) > :global(*) {
			pointer-events: none;
		}

		.stage:not(.fullscreen):not(.resting).pointed :global(.player-bar),
		.stage:not(.fullscreen):has(:focus-visible) :global(.player-bar) {
			opacity: 1;
			pointer-events: auto;
		}

		.stage:not(.fullscreen):not(.resting).pointed :global(.player-edge),
		.stage:not(.fullscreen):has(:focus-visible) :global(.player-edge) {
			opacity: 1;
		}

		.stage:not(.fullscreen):not(.resting).pointed :global(.player-edge) > :global(*),
		.stage:not(.fullscreen):has(:focus-visible) :global(.player-edge) > :global(*) {
			pointer-events: auto;
		}
	}

	.stage:fullscreen,
	.stage.fullscreen {
		block-size: 100%;
		inline-size: 100%;
		border-radius: 0;
		clip-path: none;
	}

	.stage.resting :global(.player-bar),
	.stage.resting :global(.still-control) {
		opacity: 0;
		pointer-events: none;
	}

	.stage.resting :global(.player-edge) {
		opacity: 0;
	}

	.stage.resting :global(.player-edge) > :global(*) {
		pointer-events: none;
	}

	.stage.resting {
		cursor: none;
	}

	.stage.resting :global(:is(video, img, canvas)) {
		cursor: none;
	}

	.stage :global(.player-bar),
	.stage :global(.player-edge) {
		transition: opacity var(--dur-fast) var(--ease);
	}

	:global(:root[data-motion='reduce']) .stage :global(.player-bar),
	:global(:root[data-motion='reduce']) .stage :global(.player-edge),
	:global(:root[data-motion='reduce']) .stage :global(.player-progress),
	:global(:root[data-motion='reduce']) .stage :global(.still-control) {
		transition: none;
	}
</style>
