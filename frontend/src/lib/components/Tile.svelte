<script lang="ts">
	/* WHY NOT SHARED: button: the tile IS the control (a picture with nothing else in it) and the two badges in its corner are marks on a photograph. */

	import type { Snippet } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import PickMark from '$lib/components/common/PickMark.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Withheld from '$lib/components/common/Withheld.svelte';
	import { length } from '$lib/library/facts';
	import { GREYED } from '$lib/tips/greyed';
	import { letGo } from '$lib/player/let-go';
	import { picture } from '$lib/grid/pictures.svelte';
	import type { components } from '$lib/api/schema';
	import { HIDDEN_HINT, HIDDEN_VERB, HIDDEN_WORDS, markFor } from '$lib/library/sharing-marks';
	import {
		DURATION_MARK,
		GIF_MARK,
		GONE_SAYS,
		HIDDEN_MARK,
		O_COUNT_MARK,
		PINNED_MARK,
		SHARING_MARK,
		tileMarks,
		VIEWS_MARK
	} from '$lib/grid/tile-marks.svelte';

	export type TileItem = Pick<components['schemas']['AssetSummary'], 'id' | 'media_type'> &
		Partial<
			Pick<
				components['schemas']['AssetSummary'],
				| 'original_filename'
				| 'duration_ms'
				| 'resume_ms'
				| 'concealed'
				| 'shared'
				| 'restricted'
				| 'shared_here'
				| 'restricted_here'
				| 'guests_off'
				| 'hidden'
				| 'hidden_here'
				| 'unreachable'
				| 'pinned'
				| 'views'
				| 'o_count'
			>
		>;

	interface Props {
		item: TileItem;
		pinnable?: boolean;
		width: number;
		height: number;
		thumbSrc?: string;
		previewSrc?: string;
		playing?: boolean;
		picked?: boolean;
		swapPicked?: boolean;
		swapRefused?: boolean;
		importing?: boolean;
		near?: boolean;
		placeholder?: string;
		reason?: string;
		controls?: Snippet<[string]>;
		onopen?: (id: string) => void;
		onmark?: (id: string) => void;
		onhidden?: (id: string) => void;
		onhover?: (id: string, hovering: boolean) => void;
	}

	let {
		item,
		width,
		height,
		thumbSrc,
		previewSrc,
		playing = false,
		picked = false,
		swapPicked = false,
		swapRefused = false,
		importing = false,
		near = false,
		placeholder,
		reason,
		pinnable = false,
		controls,
		onopen,
		onhover,
		onmark,
		onhidden
	}: Props = $props();

	const badge = $derived(
		item.media_type === 'image'
			? null
			: item.media_type === 'gif'
				? 'GIF'
				: length(item.duration_ms)
	);

	const badgeMark = $derived(item.media_type === 'gif' ? GIF_MARK : DURATION_MARK);

	const resumeAt = $derived(
		item.resume_ms != null && item.duration_ms
			? Math.min(100, Math.max(0, (item.resume_ms / item.duration_ms) * 100))
			: null
	);

	let broken = $state(false);
	$effect(() => {
		void thumbSrc;
		broken = false;
	});

	const showsGone = $derived(item.unreachable === true);
	const says = $derived(placeholder ?? (showsGone ? GONE_SAYS : undefined));
	const arriving = $derived(importing && !showsGone);

	const KINDS: Record<string, string> = { image: 'Photo', video: 'Video', gif: 'GIF' };

	const stands = $derived(
		broken
			? 'No preview'
			: says && !thumbSrc
				? says
				: arriving || !thumbSrc
					? 'Importing\u2026'
					: badge
	);
	const called = $derived(
		[
			item.original_filename ?? KINDS[item.media_type] ?? 'File',
			broken && showsGone ? null : stands,
			showsGone && stands !== GONE_SAYS ? GONE_SAYS : null
		]
			.filter(Boolean)
			.join(', ')
	);
	const showControls = $derived(
		!item.concealed && !importing && Boolean(thumbSrc) && !phoneWidth.yes
	);

	const showMarks = $derived(!item.concealed && !importing && !phoneWidth.yes);

	const mark = $derived(markFor(tileMarks.shows(SHARING_MARK) ? item : {}, { file: true }));

	const showsPinned = $derived(item.pinned === true && pinnable && tileMarks.shows(PINNED_MARK));
	const showsSeen = $derived((item.views ?? 0) > 0 && tileMarks.shows(VIEWS_MARK));
	const showsOCount = $derived((item.o_count ?? 0) > 0 && tileMarks.shows(O_COUNT_MARK));
	const showsHidden = $derived(item.hidden === true && tileMarks.shows(HIDDEN_MARK));
	const anyMark = $derived(showsPinned || showsSeen || showsOCount || showsHidden || Boolean(mark));

	const TOP_ROW = [PINNED_MARK, VIEWS_MARK, O_COUNT_MARK, SHARING_MARK, HIDDEN_MARK] as const;

	function open() {
		if (item.concealed) return;
		onopen?.(item.id);
	}

	// quirk: A touch press also fires pointerenter, and a tile that changes under the finger can lose its click
	function pointed(event: PointerEvent, hovering: boolean) {
		if (event.pointerType === 'touch') return;
		onhover?.(item.id, hovering);
	}

	let focusedOn: string | null = null;

	function focused() {
		focusedOn = item.id;
		onhover?.(focusedOn, true);
	}

	function left() {
		const was = focusedOn;
		focusedOn = null;
		if (was === null) return;
		queueMicrotask(() => {
			if (focusedOn !== was) onhover?.(was, false);
		});
	}

	function onKeydown(event: KeyboardEvent) {
		if (event.key === 'Enter' || event.key === ' ') {
			event.preventDefault();
			open();
		}
	}
</script>

<div class="tile-frame" style:width="{width}px" style:height="{height}px">
	{#if item.concealed}
		<Hint heading="Hidden" sentence={GREYED.fileHidden}>
			<button
				type="button"
				class="tile concealed"
				class:picked
				aria-pressed={picked || undefined}
				style:width="{width}px"
				style:height="{height}px"
				aria-label="Hidden file"
				disabled
			>
				<Withheld label="Hidden" />
			</button>
		</Hint>
	{:else}
		<button
			type="button"
			class="tile"
			class:picked
			class:swap-marked={swapPicked || swapRefused}
			aria-label={called}
			aria-pressed={picked || undefined}
			style:width="{width}px"
			style:height="{height}px"
			onclick={open}
			onkeydown={onKeydown}
			onpointerenter={(event) => pointed(event, true)}
			onpointerleave={(event) => pointed(event, false)}
			onfocus={focused}
			onblur={left}
		>
			{#if broken}
				<span class="flat missing">
					{#if !showsGone}<Icon name="hide_image" size={16} label="No preview" />{/if}
				</span>
			{:else if says && !thumbSrc}
				{#if reason && !showsGone}
					<Tooltip label={reason} placement="bottom">
						<span class="flat still" aria-label={says}>
							<span class="shimmer-label">{says}</span>
						</span>
					</Tooltip>
				{:else}
					<span class="flat still" class:beneath={showsGone} aria-label={says}>
						<span class="shimmer-label">{says}</span>
					</span>
				{/if}
			{:else if arriving || !thumbSrc}
				<span class="shimmer" aria-label="Importing">
					<span class="shimmer-label">Importing&hellip;</span>
				</span>
			{:else}
				<img
					src={near ? undefined : thumbSrc}
					alt=""
					loading={near ? undefined : 'lazy'}
					decoding="async"
					onerror={() => (broken = true)}
					{@attach near ? picture(() => thumbSrc) : undefined}
				/>

				{#if playing && previewSrc}
					<video
						src={previewSrc}
						autoplay
						muted
						loop
						playsinline
						disablepictureinpicture
						{@attach letGo}
					></video>
				{/if}

				<span class="scrim"></span>

				{#if resumeAt !== null}
					<span class="progress" aria-hidden="true">
						<span class="progress-fill" style:inline-size="{resumeAt}%"></span>
					</span>
				{/if}

				{#if badge && tileMarks.shows(badgeMark)}
					<span
						class="duration tile-badge {tileMarks.revealed(badgeMark)}"
						data-format={item.media_type === 'gif' ? 'gif' : undefined}
					>
						{badge}
					</span>
				{/if}
			{/if}

			{#if showsGone && !item.concealed}
				<span class="centre-mark">
					<Tooltip
						label="Sift can't connect to this file's folder or drive. The file is still in your library with its Tags, People and ratings."
						placement="bottom"
					>
						<span class="mark tile-badge tile-badge-square gone">
							<Icon
								name="unknown_document"
								size={16}
								label={says && !thumbSrc ? undefined : GONE_SAYS}
							/>
						</span>
					</Tooltip>
				</span>
			{/if}
		</button>
	{/if}

	{#if showMarks && anyMark}
		<span class="marks">
			{#snippet pinnedMark()}
				{#if showsPinned}
					<Tooltip label="Pinned to the top" placement="bottom">
						<span
							class="mark tile-badge tile-badge-square pinned {tileMarks.revealed(PINNED_MARK)}"
						>
							<Icon name="keep" size={16} />
						</span>
					</Tooltip>
				{/if}
			{/snippet}
			{#snippet seenMark()}
				{#if showsSeen}
					<Tooltip
						label={item.views === 1 ? 'Viewed once' : `Viewed ${item.views} times`}
						placement="bottom"
					>
						<span class="mark tile-badge seen {tileMarks.revealed(VIEWS_MARK)}">
							<Icon name="visibility" size={16} />
							<span class="tally">{item.views}</span>
						</span>
					</Tooltip>
				{/if}
			{/snippet}
			{#snippet oCountMark()}
				{#if showsOCount}
					<Tooltip
						label={item.o_count === 1 ? 'O counter: 1' : `O counter: ${item.o_count}`}
						placement="bottom"
					>
						<span class="mark tile-badge seen {tileMarks.revealed(O_COUNT_MARK)}">
							<Icon name="water_drop" size={16} />
							<span class="tally">{item.o_count}</span>
						</span>
					</Tooltip>
				{/if}
			{/snippet}
			{#snippet sharingMark()}
				{#if mark}
					<Hint
						heading={mark.verb}
						tone={mark.kind === 'restricted' ? 'restrict' : mark.kind === 'both' ? 'both' : 'share'}
						sentence={mark.sentence}
						placement="bottom"
					>
						<button
							type="button"
							class="mark tile-badge tile-badge-square {tileMarks.revealed(SHARING_MARK)}"
							class:restricted={mark.kind === 'restricted'}
							class:both={mark.kind === 'both'}
							aria-label="{mark.words}. Open sharing"
							onclick={() => onmark?.(item.id)}
						>
							<Icon name={mark.icon} size={16} filled={mark.filled} />
						</button>
					</Hint>
				{/if}
			{/snippet}
			{#snippet hiddenMark()}
				{#if showsHidden}
					<Hint heading={HIDDEN_VERB} tone="hidden" sentence={HIDDEN_HINT} placement="bottom">
						<button
							type="button"
							class="mark tile-badge tile-badge-square vaulted {tileMarks.revealed(HIDDEN_MARK)}"
							aria-label="{HIDDEN_WORDS}. Open hidden"
							onclick={() => onhidden?.(item.id)}
						>
							<Icon name="visibility_off" size={16} filled={item.hidden_here === true} />
						</button>
					</Hint>
				{/if}
			{/snippet}
			{#each tileMarks.restingFirst(TOP_ROW) as key (key)}
				{@const draw = {
					[PINNED_MARK]: pinnedMark,
					[VIEWS_MARK]: seenMark,
					[O_COUNT_MARK]: oCountMark,
					[SHARING_MARK]: sharingMark,
					[HIDDEN_MARK]: hiddenMark
				}[key]}
				{@render draw()}
			{/each}
		</span>
	{/if}

	{#if controls && showControls}
		<span class="controls">{@render controls(item.id)}</span>
	{/if}

	{#if swapRefused}
		<PickMark purpose="refused" />
	{:else if swapPicked}
		<PickMark purpose="swap" />
	{/if}
	{#if picked}
		<span class="ring" aria-hidden="true"></span>
		<span class="selected-check" aria-hidden="true"><Icon name="check" size={16} /></span>
	{/if}
</div>

<style>
	.tile-frame {
		position: relative;
		flex: none;
		--pick-radius: var(--tile-radius);
		--pick-layer: 3;
		container-type: size;
	}

	.tile {
		position: relative;
		display: block;
		width: 100%;
		height: 100%;
		padding: 0;
		border: 0;
		border-radius: var(--tile-radius);
		background: var(--sift-surface-2);
		--centre-size: var(--tile-chip-height);
		overflow: hidden;
		cursor: pointer;
		outline: none;
		transition:
			transform var(--dur-fast) var(--ease),
			translate var(--dur-fast) var(--ease),
			box-shadow var(--dur-fast) var(--ease);
	}

	.tile:focus-visible::after {
		content: '';
		position: absolute;
		inset: 0;
		border-radius: inherit;
		box-shadow: var(--focus-ring);
		pointer-events: none;
		z-index: 3;
	}

	.tile-frame:has(:focus-visible):not(:has(.tile.concealed))
		> :is(.tile, .marks, .controls, .ring, .selected-check) {
		translate: 0 var(--lift-y);
	}

	@media (hover: hover) {
		.tile-frame:hover:not(:has(.tile.concealed))
			> :is(.tile, .marks, .controls, .ring, .selected-check) {
			translate: 0 var(--lift-y);
		}

		.tile-frame:hover .tile:not(.concealed) {
			box-shadow: var(--elev-tile-lift);
			z-index: 2;
		}

		.tile-frame:hover .tile:not(.concealed):not(.picked) :is(img, video) {
			scale: 1.04;
		}

		.tile-frame:hover .scrim {
			opacity: 1;
		}
	}

	.tile-frame > :is(.marks, .controls, .ring, .selected-check) {
		transition: translate var(--dur-fast) var(--ease);
	}

	.tile-frame:has(:focus-visible) .tile:not(.concealed) {
		box-shadow: var(--elev-tile-lift);
		z-index: 2;
	}

	.tile-frame:has(> .tile:active:not(.concealed))
		> :is(.tile, .marks, .controls, .ring, .selected-check) {
		translate: none;
	}

	.tile-frame .tile:not(.concealed):active {
		box-shadow: none;
	}

	.tile-frame:has(:focus-visible) .tile:not(.concealed):not(.picked) :is(img, video) {
		scale: 1.04;
	}

	.tile.concealed {
		cursor: default;
	}

	.ring {
		position: absolute;
		inset: 0;
		z-index: 4;
		border-radius: var(--tile-radius);
		box-shadow: var(--selected-ring);
		pointer-events: none;
	}

	.tile.picked {
		padding: var(--selected-ring-width);
	}

	.tile.picked img,
	.tile.picked video {
		border-radius: calc(var(--tile-radius) - var(--selected-ring-width));
	}

	img,
	video {
		width: 100%;
		height: 100%;
		transition: scale var(--dur-fast) var(--ease);
		object-fit: cover;
		display: block;
	}

	video {
		position: absolute;
		inset: 0;
	}

	.flat {
		display: block;
		width: 100%;
		height: 100%;
		background: var(--sift-surface-3);
	}

	.flat.missing {
		display: grid;
		place-items: center;
		color: var(--sift-ink-3);
	}

	.flat.still {
		display: grid;
		place-items: center;
	}

	.flat.beneath {
		grid-template-rows: repeat(2, minmax(0, 1fr));
		place-items: start center;
	}

	.flat.beneath .shimmer-label {
		grid-row: 2;
		margin-block-start: calc(var(--centre-size) / 2 + var(--space-1));
	}

	.shimmer {
		display: grid;
		place-items: center;
		width: 100%;
		height: 100%;
		background: linear-gradient(
			90deg,
			var(--sift-surface-2) 0%,
			var(--sift-surface-3) 50%,
			var(--sift-surface-2) 100%
		);
		background-size: 200% 100%;
		--pan-from: 200%;
		--pan-to: -200%;
		animation: pan var(--dur-loop) linear infinite;
	}

	.shimmer-label {
		max-width: 100%;
		padding-inline: var(--space-2);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.scrim {
		position: absolute;
		inset: 0;
		background: linear-gradient(to top, rgb(6 7 10 / 0.55), transparent 45%);
		opacity: 0;
		transition: opacity var(--dur-fast) var(--ease);
		pointer-events: none;
	}

	.tile:focus-visible .scrim {
		opacity: 1;
	}

	.progress {
		position: absolute;
		inset-block-end: 0;
		inset-inline: 0;
		block-size: var(--progress-line);
		background: var(--sift-scrim);
		pointer-events: none;
	}

	.progress-fill {
		display: block;
		block-size: 100%;
		background: var(--sift-accent);
	}

	.duration {
		position: absolute;
		right: var(--tile-chip-inset);
		bottom: var(--tile-chip-inset);
		padding-block-start: var(--tile-chip-ink);
		pointer-events: none;
	}

	.seen {
		padding-inline-start: var(--space-1);
	}

	.gone {
		color: var(--sift-warn);
	}

	.pinned {
		color: var(--sift-ink);
	}

	.tally {
		padding-block-start: var(--tile-chip-ink);
	}

	.marks {
		position: absolute;
		z-index: 3;
		left: var(--tile-chip-inset);
		top: var(--tile-chip-inset);
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	.centre-mark {
		position: absolute;
		z-index: 1;
		inset: 0;
		display: grid;
		place-items: center;
	}

	.tile.swap-marked {
		--centre-size: var(--icon-34);
	}

	.tile.swap-marked .centre-mark {
		place-items: start center;
		padding-block-start: max(
			var(--space-1),
			calc(50cqh - var(--icon-34) / 2 - var(--space-1) - var(--tile-chip-height))
		);
	}

	.mark {
		border: 0;
		cursor: pointer;
	}

	.mark.restricted {
		color: var(--sift-bad-text);
	}

	.mark.both {
		color: var(--sift-warn);
	}

	.mark.vaulted {
		color: var(--sift-ink);
	}

	.controls {
		position: absolute;
		z-index: 3;
		inset: auto var(--tile-chip-inset) var(--tile-chip-inset) var(--tile-chip-inset);
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	@container (max-height: 140px) {
		.marks > * {
			display: none;
		}
	}

	:global(:root[data-motion='reduce']) .shimmer {
		animation: none;
	}

	:global(:root[data-motion='reduce'])
		.tile-frame
		> :is(.tile, .marks, .controls, .ring, .selected-check) {
		translate: none;
		transition: none;
	}

	:global(:root[data-motion='reduce']) .tile,
	:global(:root[data-motion='reduce']) .scrim {
		transition: none;
	}

	:global(:root[data-motion='reduce']) .tile-frame:hover .tile:not(.concealed) :is(img, video) {
		scale: 1;
		transition: none;
	}
</style>
