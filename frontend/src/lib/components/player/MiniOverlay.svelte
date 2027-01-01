<script lang="ts">
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import { keepFocusOnPress } from '$lib/components/common/menu-touch';
	import { noticeLabel, noticeWords } from '$lib/player/facts';
	import type { PlaybackPlan } from '$lib/player/playback';
	import { mini } from '$lib/player/mini.svelte';
	import { spriteUrl } from '$lib/entity/art';
	import { ACTS, keyOf } from '$lib/player/acts';
	import type Player from './Player.svelte';
	import StageNotice from './StageNotice.svelte';
	import Scrubber from './Scrubber.svelte';

	interface Props {
		asset: NonNullable<typeof mini.asset> | null;
		clip: boolean;
		bar: boolean;
		showing: boolean;
		plan: PlaybackPlan | null;
		playing: boolean;
		player: ReturnType<typeof Player> | null;
		playedTo: number;
		length: number;
		around: { back: boolean; forward: boolean };
		edges: boolean;
		onwalk: (forward: boolean) => void;
	}

	let {
		asset,
		clip,
		bar,
		showing,
		plan,
		playing,
		player,
		playedTo,
		length,
		around,
		edges,
		onwalk
	}: Props = $props();
</script>

{#if clip && asset}
	{#if noticeWords(plan, null)}
		<div class="notice" class:bar class:showing>
			<StageNotice label={noticeLabel(plan, null)}>{noticeWords(plan, null)}</StageNotice>
		</div>
	{/if}

	<div class="tapped" class:bar class:showing aria-hidden={!showing}>
		<Tooltip
			label={playing ? ACTS.pause : ACTS.play}
			shortcut={keyOf(playing ? 'pause' : 'play', 'mini')}
		>
			<Button
				tone="ghost"
				class="tap"
				icon={playing ? 'pause' : 'play_arrow'}
				aria-label={playing ? ACTS.pause : ACTS.play}
				tabindex={showing ? 0 : -1}
				onpointerdown={keepFocusOnPress}
				onclick={() => player?.togglePlayback()}
				ondblclick={(event) => event.stopPropagation()}
			/>
		</Tooltip>
	</div>

	{#if !bar}
		<div class="timeline-slot" class:showing aria-hidden={!showing}>
			<Scrubber
				position={playedTo}
				duration={length}
				sheet={asset.sprite}
				sheetUrl={spriteUrl({ id: asset.id, art: asset.art })}
				onseek={(seconds) => player?.goTo(seconds)}
			/>
		</div>
	{/if}
{/if}
{#if edges && (around.back || around.forward)}
	<div class="tapped" class:bar class:showing aria-hidden={!showing}>
		{#if around.back}
			<span class="edge back">
				<Tooltip label={ACTS.previous} shortcut={keyOf('previous', 'mini')}>
					<Button
						tone="ghost"
						class="tap"
						icon="skip_previous"
						aria-label={ACTS.previous}
						tabindex={showing ? 0 : -1}
						onpointerdown={keepFocusOnPress}
						onclick={() => onwalk(false)}
						ondblclick={(event) => event.stopPropagation()}
					/>
				</Tooltip>
			</span>
		{/if}
		{#if around.forward}
			<span class="edge forward">
				<Tooltip label={ACTS.next} shortcut={keyOf('next', 'mini')}>
					<Button
						tone="ghost"
						class="tap"
						icon="skip_next"
						aria-label={ACTS.next}
						tabindex={showing ? 0 : -1}
						onpointerdown={keepFocusOnPress}
						onclick={() => onwalk(true)}
						ondblclick={(event) => event.stopPropagation()}
					/>
				</Tooltip>
			</span>
		{/if}
	</div>
{/if}

<style>
	.notice {
		position: absolute;
		inset-block-start: calc(var(--grip-band, 28px) + var(--space-2));
		inset-inline-end: var(--space-2);
		z-index: 5;
		opacity: 0;
		pointer-events: none;
		transition: opacity var(--dur-fast) var(--ease);
	}

	.notice.showing {
		opacity: 1;
		pointer-events: auto;
	}

	.tapped {
		position: absolute;
		inset: 0;
		z-index: 4;
		display: flex;
		align-items: center;
		justify-content: center;
		pointer-events: none;
		opacity: 0;
		visibility: hidden;
		transition:
			opacity var(--dur-base) var(--ease),
			visibility var(--dur-base) linear;
	}

	.tapped.showing {
		opacity: 1;
		visibility: visible;
		transition: opacity var(--dur-fast) var(--ease);
	}

	.tapped :global(.tap) {
		pointer-events: auto;
		border-radius: 50%;
		background: color-mix(in oklab, var(--sift-bg) 70%, transparent);
		color: var(--sift-ink);
		transition: background var(--dur-instant) var(--ease);
	}

	.tapped :global(.tap:hover) {
		background: color-mix(in oklab, var(--sift-bg) 85%, transparent);
	}

	.tapped :global(.edge) {
		position: absolute;
		inset-block-start: 50%;
		translate: 0 -50%;
	}

	.tapped :global(.edge.back) {
		inset-inline-start: var(--space-2);
	}

	.tapped :global(.edge.forward) {
		inset-inline-end: var(--space-2);
	}

	.timeline-slot {
		position: absolute;
		inset-block-end: 2px;
		inset-inline: var(--frame-corner, var(--radius-md));
		z-index: 4;
		opacity: 0;
		visibility: hidden;
		transition:
			opacity var(--dur-base) var(--ease),
			visibility var(--dur-base) linear;
	}

	.timeline-slot.showing {
		opacity: 1;
		visibility: visible;
		transition: opacity var(--dur-fast) var(--ease);
	}

	:global(:root[data-motion='reduce']) .tapped,
	:global(:root[data-motion='reduce']) .timeline-slot {
		transition: none;
	}

	.tapped.bar,
	.notice.bar {
		display: none;
	}
</style>
