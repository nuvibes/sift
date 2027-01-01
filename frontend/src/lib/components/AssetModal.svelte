<script lang="ts" module>
	let pressed: { tile: Element; at: number } | null = null;

	const PRESS_OPENS_MS = 1000;

	if (typeof window !== 'undefined') {
		window.addEventListener(
			'pointerdown',
			(event) => {
				const tile = event.target instanceof Element ? event.target.closest('.tile-frame') : null;
				pressed = tile === null ? null : { tile, at: performance.now() };
			},
			{ capture: true, passive: true }
		);
	}

	function takePressedTile(): Element | null {
		const was = pressed;
		pressed = null;
		return was !== null && performance.now() - was.at < PRESS_OPENS_MS ? was.tile : null;
	}
</script>

<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import Copyable from '$lib/components/record/Copyable.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import { onDestroy, onMount, untrack } from 'svelte';
	import { keystrokeIsUnanswered } from '$lib/shell/layers';
	import { fromPlace } from '$lib/shell/motion.svelte';
	import { stageTransition, takePlace } from '$lib/components/player/motion';
	import { stepArrival, type SwipeWay } from '$lib/components/player/swipe';
	import Veil from '$lib/components/common/Veil.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import AssetView, { type AssetDetail } from '$lib/components/AssetView.svelte';
	import {
		canStepBack,
		canStepForward,
		dismissingAsset,
		dropAhead,
		lookAhead,
		placeInList,
		playOn as playOnFrom,
		runGoesOn,
		showAsset,
		showStranger,
		stepAwayFrom,
		stepBack,
		stepForward
	} from '$lib/player/asset-view';
	import { dwell } from '$lib/player/dwell.svelte';
	import { mini } from '$lib/player/mini.svelte';
	import { run } from '$lib/player/run.svelte';
	import { ACTS } from '$lib/player/acts';

	interface Props {
		id: string;
		onclose: () => void;
		startAt?: number | null;
		playUntil?: number | null;
	}

	let { id, onclose, startAt = null, playUntil = null }: Props = $props();

	let dialog = $state<HTMLElement | null>(null);

	let leftFrom: string | null = null;

	function dismiss(): void {
		if (leftFrom === id) return;
		leftFrom = id;
		dismissingAsset();
		onclose();
	}

	const forward = $derived(canStepForward(id));
	const back = $derived(canStepBack(id));
	const place = $derived(placeInList(id));
	const playOn = $derived(runGoesOn(id, { pictures: dwell.pictures }));

	async function nextInRun(): Promise<string> {
		return (await playOnFrom(id, endRule())) ?? id;
	}

	function endRule() {
		return { pictures: dwell.pictures, wraps: !dwell.stopsAtTheEnd };
	}

	function started(): void {
		if (playOn && run.movesOnAfter(dwell.mode)) lookAhead(id, endRule());
	}
	onDestroy(() => {
		if (!toCorner) dropAhead();
	});

	let reachedByRun = $state<string | null>(null);

	function playedThrough(): void {
		void nextInRun().then((to) => {
			reachedByRun = to;
			showAsset(to);
		});
	}

	let named = $state<string | null>(null);

	const openedOn = untrack(() => id);
	const tile = takePressedTile();

	function tilePlace(): DOMRect | null {
		if (tile === null || !tile.isConnected) return null;
		const place = tile.getBoundingClientRect();
		const onScreen =
			place.width > 0 && place.bottom > 0 && place.top < window.innerHeight && place.right > 0;
		return onScreen ? place : null;
	}

	let toCorner = false;
	$effect(() => {
		if (mini.handover) toCorner = true;
	});

	function comes(node: Element) {
		return phoneWidth.yes
			? fromPlace(node, { from: () => (id === openedOn ? tilePlace() : null) })
			: stageTransition(node, {
					from: takePlace,
					leave: () => (toCorner ? 'fade' : 'shrink')
				});
	}

	let pulled = $state(0);

	let stepping: { to: string; way: SwipeWay } | null = null;

	function stepped(to: string | null, way: SwipeWay, carried = false): boolean {
		if (to === null) return false;
		stepping = phoneWidth.yes && !carried ? { to, way } : null;
		reachedByRun = null;
		showAsset(to);
		return true;
	}

	async function steppedByFinger(way: SwipeWay): Promise<boolean> {
		return stepped(way === 'next' ? await stepForward(id) : stepBack(id), way, true);
	}

	function loaded(asset: AssetDetail): void {
		named = asset.filename ?? asset.original_filename ?? null;
		if (stepping === null || stepping.to !== asset.id) return;
		const { way } = stepping;
		stepping = null;
		void stepArrival(dialog, way);
	}

	onMount(() => {
		void dwell.load();
		const returnTo = document.activeElement as HTMLElement | null;
		const openedByKeyboard = returnTo?.matches?.(':focus-visible') ?? false;
		dialog?.focus();
		return () => {
			if (openedByKeyboard) returnTo?.focus?.();
		};
	});

	function trap(event: KeyboardEvent) {
		if (event.key !== 'Tab' || !dialog) return;
		const focusable = dialog.querySelectorAll<HTMLElement>(
			'a[href], button:not([disabled]), input, select, textarea, [tabindex]:not([tabindex="-1"])'
		);
		if (focusable.length === 0) {
			event.preventDefault();
			dialog.focus();
			return;
		}
		const first = focusable[0];
		const last = focusable[focusable.length - 1];
		const active = document.activeElement;

		if (event.shiftKey && (active === first || active === dialog)) {
			event.preventDefault();
			last.focus();
		} else if (!event.shiftKey && active === last) {
			event.preventDefault();
			first.focus();
		}
	}

	async function gone(deleted: string) {
		const to = await stepAwayFrom(deleted);
		if (to === null) {
			dismiss();
			return;
		}
		reachedByRun = null;
		showAsset(to);
	}

	function onKeydown(event: KeyboardEvent) {
		if (event.key === 'Escape') {
			if (!keystrokeIsUnanswered(event)) return;
			dismiss();
			return;
		}
		trap(event);
	}
</script>

<svelte:window onkeydown={onKeydown} />

<Veil label={ACTS.close} layer="asset" onclose={dismiss} />

<div
	class="sheet"
	class:fills={phoneWidth.yes}
	class:pulled={pulled > 0}
	style:translate={pulled > 0 ? `${pulled}px 0` : undefined}
	role="dialog"
	aria-modal="true"
	aria-label={named ?? 'File'}
	tabindex="-1"
	bind:this={dialog}
	transition:comes
>
	{#if phoneWidth.yes}
		<div class="head">
			<Tooltip label={ACTS.close}>
				<Button tone="ghost" icon="arrow_back" aria-label={ACTS.close} onclick={dismiss} />
			</Tooltip>
			<div class="title">
				{#if named}<Copyable text={named} what="The filename" class="filename" shrinks />{/if}
			</div>
			{#if place}
				<span class="place">{counted(place.at)} of {counted(place.of)}</span>
			{/if}
		</div>
	{/if}
	<Scroller>
		<div class="body">
			<AssetView
				{id}
				{startAt}
				{playUntil}
				onloaded={loaded}
				onnext={forward ? () => void stepForward(id).then((to) => stepped(to, 'next')) : undefined}
				onprevious={back ? () => stepped(stepBack(id), 'previous') : undefined}
				oncarried={steppedByFinger}
				onpulled={(x) => (pulled = x)}
				onplayedthrough={playOn ? playedThrough : undefined}
				reachedByRun={reachedByRun === id}
				onstarted={started}
				onopen={(other, runs) => {
					reachedByRun = null;
					showStranger(other, id, runs);
				}}
				ongone={(deleted) => void gone(deleted)}
				onclose={dismiss}
			/>
		</div>
	</Scroller>
</div>

<style>
	.body {
		padding-inline-end: var(--sheet-gutter);
	}

	.sheet {
		position: fixed;
		z-index: var(--z-asset-sheet);
		--sheet-top: calc(var(--window-chrome) + var(--space-2) + var(--topbar-height) + 1px);
		inset: var(--sheet-top) 50% auto auto;
		translate: 50% 0;
		--sheet-width: min(1125px, 94vw);
		width: var(--sheet-width);
		max-height: calc(100dvh - var(--sheet-top) - var(--space-2));
		--sheet-gutter: var(--scroll-bar);
		--stage-height: round(
			down,
			min(75vh, calc((var(--sheet-width) - 2 * var(--space-4) - var(--sheet-gutter)) * 9 / 16)),
			1px
		);
		display: grid;
		grid-template-rows: minmax(0, 1fr);
		padding: var(--space-4);
		border-radius: var(--radius-xl);
		background: var(--sheet-ground, var(--sift-surface-2));
		border: 1px solid var(--sift-line);
		box-shadow: var(--elev-3);
	}

	.sheet:focus-visible {
		box-shadow: var(--elev-3);
	}

	.sheet.fills {
		inset: 0;
		translate: none;
		width: auto;
		max-height: none;
		grid-template-rows: var(--topbar-height) minmax(0, 1fr);
		padding: var(--safe-top) var(--safe-right) var(--safe-bottom) var(--safe-left);
		border: 0;
		border-radius: 0;
		box-shadow: none;
		--sheet-ground: var(--sift-bg);
		--stage-radius: 0;
		--stage-height: var(--phone-stage-height);
	}

	.sheet.fills:not(.pulled) {
		transition: translate var(--dur-fast) var(--ease);
	}

	.sheet.fills:focus-visible {
		box-shadow: none;
	}

	.sheet.fills .body {
		padding-inline-end: 0;
	}

	.sheet.fills .head,
	.sheet.fills :global(.acts.fills) {
		transition:
			opacity var(--dur-fast) var(--ease),
			visibility var(--dur-fast) var(--ease);
	}

	.sheet.fills:has(:global(.stage[data-alone])) .head,
	.sheet.fills:has(:global(.stage[data-alone])) :global(.acts.fills) {
		opacity: 0;
		visibility: hidden;
	}

	.head :global(button) {
		min-inline-size: var(--touch-target);
		min-block-size: var(--touch-target);
	}

	.head {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 0;
		padding-inline: var(--space-2);
	}

	.title {
		display: flex;
		flex: 1 1 0;
		min-inline-size: 0;
	}

	.place {
		flex: none;
		padding-inline-end: var(--space-2);
		font: var(--text-label);
		font-variant-numeric: tabular-nums;
		color: var(--sift-ink-2);
	}

	.title.title :global(.filename) {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font: var(--text-body);
		color: var(--sift-ink);
	}

	@media (pointer: coarse) and (max-height: 500px) and (min-width: 540px) and (max-width: 1023px) {
		.sheet.fills {
			grid-template-rows: minmax(0, 1fr);
			--strip-bar: min(60%, calc(9 * var(--touch-target)));
		}

		.sheet.fills > .head,
		.sheet.fills > :global(.scroll-root) {
			grid-area: 1 / 1;
		}

		.head {
			z-index: 1;
			align-self: start;
			block-size: var(--topbar-height);
			margin-inline-end: var(--strip-bar);
		}

		.sheet.fills :global(.acts.fills) {
			position: absolute;
			inset-block-start: 0;
			inset-inline-end: 0;
			inline-size: var(--strip-bar);
		}

		.head,
		.sheet.fills :global(.acts.fills) {
			background: var(--sift-scrim);
			transition: opacity var(--dur-fast) var(--ease);
		}

		.sheet.fills:has(:global(.stage.resting)) .head,
		.sheet.fills:has(:global(.stage.resting)) :global(.acts.fills) {
			opacity: 0;
			pointer-events: none;
		}

		.sheet.fills :global(.stage:not(.fullscreen) > .notice) {
			inset-block-start: calc(var(--topbar-height) + var(--space-2));
		}
	}
</style>
