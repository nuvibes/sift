<script lang="ts">
	/*
	 * The Audio player standing at one end of Theater's bar: the grip, the transport, the sound and
	 * the ways out. The picture is the panel's own, placed beside these by `MiniPlayer`. Dragged to the
	 * other end, or pressed, it moves there, and the end it was left at is the account's.
	 */
	import { onMount } from 'svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { Button, Hint } from '$lib/components/common';
	import { mini } from '$lib/player/mini.svelte';
	import { ACTS } from '$lib/player/acts';
	import { beside, endAt } from '$lib/theater/beside.svelte';
	import {
		recallInterfaceState,
		rememberTheaterAudioEnd,
		theaterAudioEnd,
		type BarEnd
	} from '$lib/shell/interface-state.svelte';
	import type Player from './Player.svelte';
	import Transport, { NOTHING_AFTER, NOTHING_BEFORE } from './Transport.svelte';
	import { sentenceOf } from '$lib/tips/hints';

	interface Props {
		concealed: boolean;
		playing: boolean;
		player: ReturnType<typeof Player> | null;
		around: { back: boolean; forward: boolean };
		onwalk: (forward: boolean) => void;
		onexpand: () => void;
		/** Short of room: the ways up to the mini player and full size are left out. */
		tight?: boolean;
		/** The end drawn, where it is not the account's (the DESIGN GALLERY). */
		end?: BarEnd;
	}

	let {
		concealed,
		playing,
		player,
		around,
		onwalk,
		onexpand,
		tight = false,
		end
	}: Props = $props();

	const HIDDEN_REASON = 'This file is hidden';

	/* The end the account last left it at, read once it is drawn. */
	onMount(() => void recallInterfaceState());

	const standsAt = $derived(end ?? theaterAudioEnd());
	const moveWords = $derived(
		standsAt === 'left' ? 'Move to the right end' : 'Move to the left end'
	);

	/* Further than this and a press on the grip is a drag. */
	const SLOP = 4;
	let from: number | null = null;
	let dragged = false;

	/* Drawn at a given end (the DESIGN GALLERY), it moves nobody's. */
	function settle(to: BarEnd) {
		if (end === undefined && to !== standsAt) rememberTheaterAudioEnd(to);
	}

	function grab(event: PointerEvent) {
		if (event.button !== 0) return;
		from = event.clientX;
		dragged = false;
		(event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId);
	}

	function slide(event: PointerEvent) {
		if (from === null) return;
		beside.dragged = event.clientX - from;
		if (Math.abs(beside.dragged) > SLOP) dragged = true;
	}

	function letGo(event: PointerEvent) {
		if (from === null) return;
		from = null;
		beside.dragged = 0;
		if (dragged && beside.foot) settle(endAt(event.clientX, beside.foot.centre));
	}

	/* A press without a drag, or Enter and Space, goes to the other end. */
	function pressed() {
		if (dragged) {
			dragged = false;
			return;
		}
		settle(standsAt === 'left' ? 'right' : 'left');
	}

	const muted = $derived(player?.isMuted() ?? false);
	const muteWords = $derived(concealed ? HIDDEN_REASON : muted ? ACTS.unmute : ACTS.mute);
</script>

<!-- No key on any tooltip: on Theater the wall answers the keys, not the Audio player. -->
<div class="beside-parts">
	<div class="beside-grip-at">
		<Tooltip label={moveWords} placement="top">
			<Button
				tone="ghost"
				icon="drag_indicator"
				class="beside-grip"
				aria-label={moveWords}
				onpointerdown={grab}
				onpointermove={slide}
				onpointerup={letGo}
				onpointercancel={letGo}
				onclick={pressed}
			/>
		</Tooltip>
	</div>
	<div class="beside-transport">
		<Transport
			{playing}
			onplay={() => player?.togglePlayback()}
			playable={!concealed}
			playWhy={concealed ? HIDDEN_REASON : undefined}
			onback={around.back ? () => onwalk(false) : undefined}
			onforward={around.forward ? () => onwalk(true) : undefined}
			backWhy={NOTHING_BEFORE}
			forwardWhy={NOTHING_AFTER}
			keyboard={null}
			placement="top"
		/>
	</div>
	<div class="beside-ends">
		<Hint
			heading={muted ? ACTS.unmute : ACTS.mute}
			sentence={concealed ? sentenceOf(HIDDEN_REASON) : ''}
			placement="top"
		>
			<Button
				tone="ghost"
				icon={muted ? 'volume_off' : 'volume_up'}
				aria-label={muteWords}
				disabled={!player}
				onclick={() => player?.toggleSound()}
			/>
		</Hint>
		{#if !tight}
			<Tooltip label={ACTS.miniPlayer} placement="top">
				<Button
					tone="ghost"
					icon="picture_in_picture"
					aria-label={ACTS.miniPlayer}
					onclick={() => mini.toPanel()}
				/>
			</Tooltip>
			<Tooltip label={ACTS.fullSize} placement="top">
				<Button tone="ghost" icon="open_in_full" aria-label={ACTS.fullSize} onclick={onexpand} />
			</Tooltip>
		{/if}
		<Tooltip label={ACTS.close} placement="top">
			<Button tone="ghost" icon="close" aria-label={ACTS.close} onclick={() => mini.close()} />
		</Tooltip>
	</div>
</div>

<style>
	/* Each part stands in a named area of the panel's grid: 'grip', 'transport' and 'ends'. */
	.beside-parts {
		display: contents;
	}

	.beside-grip-at {
		grid-area: grip;
		display: flex;
	}

	.beside-parts :global(.btn.beside-grip) {
		cursor: grab;
		touch-action: none;
	}

	.beside-parts :global(.btn.beside-grip:active) {
		cursor: grabbing;
	}

	.beside-transport {
		grid-area: transport;
		display: flex;
	}

	.beside-ends {
		grid-area: ends;
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}
</style>
