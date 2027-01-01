<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { markFor } from '$lib/library/sharing-marks';
	import type { SettingsPanel } from './panel.svelte';
	import {
		ALWAYS,
		DURATION_MARK,
		FAVORITE_MARK,
		GIF_MARK,
		HIDDEN_MARK,
		NEVER,
		ON_HOVER,
		O_COUNT_MARK,
		PINNED_MARK,
		RATING_MARK,
		SHARING_MARK,
		tileMarks,
		VIEWS_MARK,
		type MarkAnswer
	} from '$lib/grid/tile-marks.svelte';

	interface Props {
		declarations: SettingsPanel;
	}

	let { declarations }: Props = $props();

	const CYCLE: MarkAnswer[] = [ALWAYS, ON_HOVER, NEVER];

	const SAID: Record<MarkAnswer, string> = {
		[ALWAYS]: 'always',
		[ON_HOVER]: 'only when you point at the tile',
		[NEVER]: 'never'
	};

	function step(key: string): void {
		const at = CYCLE.indexOf(tileMarks.answer(key));
		void tileMarks.set(key, CYCLE[(at + 1) % CYCLE.length]).catch(() => {});
	}

	function named(key: string): string {
		return declarations.entry(key)?.label ?? '';
	}

	function explained(key: string): string {
		return declarations.entry(key)?.help ?? '';
	}

	const shared = markFor({ shared: true, shared_here: true }, { file: true });
</script>

<div class="picture">
	<div class="ground" aria-hidden="true"></div>

	<div class="marks">
		{#each [{ key: VIEWS_MARK, icon: 'visibility' as const, tally: '24' }, { key: O_COUNT_MARK, icon: 'water_drop' as const, tally: '3' }, { key: PINNED_MARK, icon: 'keep' as const, tally: '' }, { key: SHARING_MARK, icon: shared?.icon ?? ('group' as const), tally: '' }, { key: HIDDEN_MARK, icon: 'visibility_off' as const, tally: '' }] as one (one.key)}
			<Tooltip label={`${named(one.key)}: ${explained(one.key)}`} placement="bottom">
				<Pressable
					feedback="lift"
					radius="sm"
					class="target"
					id={one.key}
					aria-label="{named(one.key)}: {SAID[tileMarks.answer(one.key)]}. Press to change."
					onclick={() => step(one.key)}
				>
					<span
						class="tile-badge answer-{tileMarks.answer(one.key)}"
						class:tile-badge-square={one.tally === ''}
					>
						<Icon name={one.icon} size={16} />
						{#if one.tally}<span class="tally">{one.tally}</span>{/if}
						<span class="crossed" aria-hidden="true"></span>
					</span>
				</Pressable>
			</Tooltip>
		{/each}
	</div>

	<div class="controls">
		<Tooltip label={`${named(FAVORITE_MARK)}: ${explained(FAVORITE_MARK)}`} placement="top">
			<Pressable
				feedback="lift"
				radius="sm"
				class="target"
				id={FAVORITE_MARK}
				aria-label="{named(FAVORITE_MARK)}: {SAID[
					tileMarks.answer(FAVORITE_MARK)
				]}. Press to change."
				onclick={() => step(FAVORITE_MARK)}
			>
				<span class="tile-badge tile-badge-square bare answer-{tileMarks.answer(FAVORITE_MARK)}">
					<Icon name="favorite" size={16} filled />
					<span class="crossed" aria-hidden="true"></span>
				</span>
			</Pressable>
		</Tooltip>

		<Tooltip label={`${named(RATING_MARK)}: ${explained(RATING_MARK)}`} placement="top">
			<Pressable
				feedback="lift"
				radius="sm"
				class="target"
				id={RATING_MARK}
				aria-label="{named(RATING_MARK)}: {SAID[tileMarks.answer(RATING_MARK)]}. Press to change."
				onclick={() => step(RATING_MARK)}
			>
				<span class="tile-badge score answer-{tileMarks.answer(RATING_MARK)}">
					3&#9733;
					<span class="crossed" aria-hidden="true"></span>
				</span>
			</Pressable>
		</Tooltip>
	</div>

	<div class="clock">
		{#each [{ key: GIF_MARK, text: 'GIF' }, { key: DURATION_MARK, text: '1:52' }] as one (one.key)}
			<Tooltip label={`${named(one.key)}: ${explained(one.key)}`} placement="top">
				<Pressable
					feedback="lift"
					radius="sm"
					class="target"
					id={one.key}
					aria-label="{named(one.key)}: {SAID[tileMarks.answer(one.key)]}. Press to change."
					onclick={() => step(one.key)}
				>
					<span class="tile-badge score answer-{tileMarks.answer(one.key)}">
						{one.text}
						<span class="crossed" aria-hidden="true"></span>
					</span>
				</Pressable>
			</Tooltip>
		{/each}
	</div>
</div>

<ul class="answer-key">
	<li><span class="tile-badge tile-badge-square answer-always"></span> Always on the tile</li>
	<li>
		<span class="tile-badge tile-badge-square answer-hover"></span> Only when you point at the tile
	</li>
	<li>
		<span class="tile-badge tile-badge-square answer-never">
			<span class="crossed" aria-hidden="true"></span>
		</span> Never
	</li>
</ul>

<style>
	.picture {
		position: relative;
		inline-size: 100%;
		max-inline-size: 420px;
		aspect-ratio: 16 / 10;
		border-radius: var(--tile-radius);
		border: 1px solid var(--sift-line);
		overflow: hidden;
		margin-block: var(--space-4);
	}

	.ground {
		position: absolute;
		inset: 0;
		background: linear-gradient(135deg, var(--sift-surface-4), var(--sift-surface-2));
	}

	.marks {
		position: absolute;
		inset-block-start: var(--tile-chip-inset);
		inset-inline-start: var(--tile-chip-inset);
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	.controls {
		position: absolute;
		inset-block-end: var(--tile-chip-inset);
		inset-inline-start: var(--tile-chip-inset);
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.clock {
		position: absolute;
		inset-block-end: var(--tile-chip-inset);
		inset-inline-end: var(--tile-chip-inset);
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	.picture :global(.target) {
		display: inline-flex;
	}

	.bare {
		background: none;
	}

	.score,
	.tally {
		padding-block-start: var(--tile-chip-ink);
	}

	.score {
		white-space: nowrap;
	}

	.answer-always {
		opacity: 1;
	}

	.answer-hover,
	.answer-never {
		opacity: 0.4;
	}

	.crossed {
		display: none;
		position: absolute;
		inset-block-start: 50%;
		inset-inline-start: 50%;
		inline-size: var(--icon-16);
		block-size: var(--icon-16);
		translate: -50% -50%;
	}

	.answer-never .crossed {
		display: block;
	}

	.crossed::before,
	.crossed::after {
		content: '';
		position: absolute;
		inset-block-start: calc(50% - 1px);
		inset-inline: 0;
		block-size: 2px;
		border-radius: var(--radius-full);
		background: var(--sift-ink);
	}

	.crossed::before {
		rotate: 45deg;
	}

	.crossed::after {
		rotate: -45deg;
	}

	.tile-badge {
		position: relative;
	}

	.answer-key {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-4);
		margin: 0;
		padding: 0;
		list-style: none;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.answer-key li {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}
</style>
