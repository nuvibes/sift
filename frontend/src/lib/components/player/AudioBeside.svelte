<script lang="ts">
	import { onMount } from 'svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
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
		tight?: boolean;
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

	onMount(() => void recallInterfaceState());

	const standsAt = $derived(end ?? theaterAudioEnd());
	const moveWords = $derived(
		standsAt === 'left' ? 'Move to the right end' : 'Move to the left end'
	);

	const SLOP = 4;
	let from: number | null = null;
	let dragged = false;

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
