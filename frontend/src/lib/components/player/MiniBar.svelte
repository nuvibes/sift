<script lang="ts">
	import { untrack } from 'svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Separator from '$lib/components/common/Separator.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Slider from '$lib/components/common/Slider.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { loudness } from '$lib/player/loudness.svelte';
	import { run } from '$lib/player/run.svelte';
	import { toggleShuffle } from '$lib/player/asset-view';
	import { nextLoopMode } from '$lib/player/loop-modes';
	import { dwell } from '$lib/player/dwell.svelte';
	import { mini } from '$lib/player/mini.svelte';
	import { spriteUrl } from '$lib/entity/art';
	import { api } from '$lib/api/client';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import type { components } from '$lib/api/schema';
	import { ACTS, keyOf } from '$lib/player/acts';
	import type Player from './Player.svelte';
	import ScrubLine from './ScrubLine.svelte';
	import Transport, { NOTHING_AFTER, NOTHING_BEFORE } from './Transport.svelte';
	import { GREYED } from '$lib/tips/greyed';
	import { sentenceOf } from '$lib/tips/hints';

	interface Props {
		asset: NonNullable<typeof mini.asset>;
		docked: boolean;
		transportHolds: boolean;
		concealed: boolean;
		showsPicture: boolean;
		holding: string;
		playing: boolean;
		player: ReturnType<typeof Player> | null;
		around: { back: boolean; forward: boolean };
		onwalk: (forward: boolean) => void;
		onexpand: () => void;
		playedTo: number;
		length: number;
	}

	let {
		asset,
		docked,
		transportHolds,
		concealed,
		showsPicture,
		holding,
		playing,
		player,
		around,
		onwalk,
		onexpand,
		playedTo,
		length
	}: Props = $props();

	const HIDDEN_REASON = 'This file is hidden';

	const timed = $derived(!concealed && !showsPicture && length > 0);

	let named = $state('');
	$effect(() => {
		const id = concealed || !docked ? null : asset.id;
		untrack(() => {
			named = '';
			if (id === null) return;
			void api
				.get<components['schemas']['AssetDetail']>(`/assets/${id}`)
				.then((file) => {
					if (mini.asset?.id === id) named = file.filename ?? '';
				})
				.catch(() => {});
		});
	});

	whenChanged(libraryChanges, () => {
		const id = asset.id;
		if (concealed || !docked) return;
		void api
			.get<components['schemas']['AssetDetail']>(`/assets/${id}`)
			.then((file) => {
				if (mini.asset?.id === id) named = file.filename ?? '';
			})
			.catch(() => {});
	});
</script>

<div class="bar-timeline">
	<ScrubLine
		position={playedTo}
		duration={length}
		sheet={asset.sprite}
		sheetUrl={spriteUrl({ id: asset.id, art: asset.art })}
		disabled={concealed || showsPicture}
		why={concealed ? sentenceOf(HIDDEN_REASON) : showsPicture ? GREYED.pictureStands : ''}
		onseek={(seconds) => player?.goTo(seconds)}
		{timed}
		keepHeight
	/>
</div>
{#if docked}
	<span class="named">
		<span class="title">{concealed ? holding : named}</span>
	</span>
{/if}
{#if transportHolds}
	<div class="transport" class:docked>
		<Transport
			{playing}
			onplay={() => player?.togglePlayback()}
			playable={!concealed}
			playWhy={concealed ? HIDDEN_REASON : undefined}
			onback={around.back ? () => onwalk(false) : undefined}
			onforward={around.forward ? () => onwalk(true) : undefined}
			backWhy={NOTHING_BEFORE}
			forwardWhy={NOTHING_AFTER}
			shuffle={{
				on: run.shuffle,
				onpress: () => toggleShuffle(asset.id),
				why: concealed ? HIDDEN_REASON : undefined
			}}
			repeat={{
				mode: dwell.mode,
				onpress: () => void dwell.choose(nextLoopMode(dwell.mode)),
				why: concealed ? HIDDEN_REASON : undefined
			}}
			playOnly={docked}
			keyboard="mini"
		/>
	</div>
{/if}
<div class="ends" class:docked>
	{#if !docked}
		{@const muted = player?.isMuted() ?? false}
		{@const muteWords = concealed ? HIDDEN_REASON : muted ? ACTS.unmute : ACTS.mute}
		<div class="volume" role="group" aria-label="Volume">
			<Hint
				heading={muted ? ACTS.unmute : ACTS.mute}
				sentence={concealed ? sentenceOf(HIDDEN_REASON) : ''}
				shortcut={player ? keyOf(muted ? 'unmute' : 'mute', 'mini') : undefined}
			>
				<Button
					tone="ghost"
					icon={muted || loudness.level === 0 ? 'volume_off' : 'volume_up'}
					aria-label={muteWords}
					disabled={!player}
					onclick={() => player?.toggleSound()}
				/>
			</Hint>
			<Hint onlyWhy heading="Volume" sentence={concealed ? sentenceOf(HIDDEN_REASON) : ''}>
				<Slider
					class="bar-level"
					label="Volume"
					valueText="{loudness.level}%"
					value={loudness.level}
					disabled={!player}
					oninput={(level: number) => loudness.set(level)}
				/>
			</Hint>
		</div>
		<Separator vertical />
	{/if}
	{#if !docked}
		<Tooltip label={ACTS.miniPlayer} shortcut={keyOf('miniPlayer', 'mini')}>
			<Button
				tone="ghost"
				icon="picture_in_picture"
				aria-label={ACTS.miniPlayer}
				onclick={() => mini.toPanel()}
			/>
		</Tooltip>
	{/if}
	<Tooltip label={ACTS.fullSize} shortcut={docked ? keyOf('fullSize', 'mini') : undefined}>
		<Button tone="ghost" icon="open_in_full" aria-label={ACTS.fullSize} onclick={onexpand} />
	</Tooltip>
	<Tooltip label={ACTS.close}>
		<Button tone="ghost" icon="close" aria-label={ACTS.close} onclick={() => mini.close()} />
	</Tooltip>
</div>

<style>
	.volume {
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	.volume :global(.bar-level) {
		inline-size: var(--space-16);
	}

	.transport.docked :global(button),
	.ends.docked :global(button) {
		inline-size: var(--touch-target);
		block-size: var(--touch-target);
	}

	.transport {
		grid-area: transport;
		display: flex;
	}

	.ends {
		grid-area: ends;
		justify-self: end;
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	.named {
		grid-area: title;
		display: flex;
		flex-direction: column;
		min-inline-size: 0;
	}

	.title {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font: var(--text-body-sm);
		color: var(--sift-ink);
	}

	.bar-timeline {
		grid-area: line;
		align-self: center;
		min-inline-size: 0;
	}

	:global(.mini.bar:not(.docked)) > .bar-timeline {
		display: grid;
		grid-template-columns: subgrid;
	}

	:global(.mini.bar:not(.docked)) > .bar-timeline > :global(.scrub-line) {
		grid-column: 1 / -1;
	}

	:global(.mini.bar:not(.docked)) > .bar-timeline > :global(.scrub-line.clocked) {
		grid-template-columns: subgrid;
	}

	:global(.mini.bar:not(.docked)) > .bar-timeline > :global(.scrub-line.clocked > .timeline) {
		grid-column: 2 / 5;
	}

	:global(.mini.bar:not(.docked)) > .bar-timeline > :global(.scrub-line.clocked > .time.end) {
		grid-column: 5;
	}

	:global(.mini.bar:not(.docked)) > .bar-timeline > :global(.scrub-line:not(.clocked)) {
		padding-inline: var(--space-3);
	}
</style>
