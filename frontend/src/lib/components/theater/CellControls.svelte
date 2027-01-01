<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import BarPanel from '$lib/components/common/BarPanel.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import NumberInput from '$lib/components/common/NumberInput.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { LOOP_SAVES, QUALITY_CHOOSES, sentenceOf } from '$lib/tips/hints';
	import Separator from '$lib/components/common/Separator.svelte';
	import PlayerBar from '$lib/components/player/PlayerBar.svelte';
	import ScreenshotButton from '$lib/components/player/ScreenshotButton.svelte';
	import ClipButton from '$lib/components/player/ClipButton.svelte';
	import { getStage } from '$lib/components/player/stage.svelte';
	import { mini } from '$lib/player/mini.svelte';
	import { stage } from '$lib/components/shell/stage.svelte';
	import { toCorner } from '$lib/theater/corner';
	import { spriteUrl } from '$lib/entity/art';
	import { usable } from '$lib/player/trickplay';
	import { aims as marks, aimsAtChosen } from '$lib/theater/aim';
	import { loopModeIcon, loopModeLabel, loopRepeats, nextLoopMode } from '$lib/player/loop-modes';
	import { clipTheStretch } from '$lib/edit/edit.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import type { Quality } from '$lib/player/playback';
	import { untrack, type Snippet } from 'svelte';
	import type { Cell } from '$lib/theater/cell.svelte';
	import { MEDIA_KINDS } from '$lib/theater/cell.svelte';
	import { MEDIA_KIND_LABELS, type Wall } from '$lib/theater/wall.svelte';
	import { pressShuffle } from '$lib/theater/orders';
	import { ACTS, keyOf } from '$lib/player/acts';

	interface Props {
		wall: Wall;
		cell: Cell;
		index: number;
		position: number;
		duration: number;
		onseek: (seconds: number) => void;
		filled?: boolean;
		picker?: Snippet<[number]>;
	}

	let { wall, cell, index, position, duration, onseek, filled = false, picker }: Props = $props();

	const frame = getStage();
	const pictured = $derived(cell.shot?.() ?? null);

	const number = $derived(index + 1);
	const silent = $derived(wall.masterMuted || cell.muted);
	const held = $derived(wall.paused || cell.paused);

	const acting = $derived(wall.addressed);
	const actingAt = $derived(wall.addressedAt);
	const goesBack = $derived(acting.some((one) => one.hasBack));

	const aims = untrack(() =>
		marks(
			wall,
			aimsAtChosen(wall, () => index)
		)
	);

	const aim = (on: boolean) => (on ? aims.onmouseenter() : aims.onmouseleave());

	const still = $derived(cell.playing !== null && cell.playing.media_type !== 'video');
	const NO_SOUND = "A picture doesn't have sound";
	const timed = $derived(cell.playing !== null && cell.playing.media_type === 'video');

	const heldCells = $derived(wall.paused ? wall.cells : cell.paused ? [cell] : []);

	function verb(what: string): string {
		return wall.everyCell ? `${what} in all cells` : `${what} in cell ${number}`;
	}

	const strip = $derived(usable(cell.sheet) ? cell.sheet : null);
	const mine = $derived(cell.playing !== null && cell.loop.owns(cell.playing.id));

	function togglePlay() {
		if (wall.paused) {
			wall.togglePause();
			return;
		}
		const next = !cell.paused;
		acting.forEach((one) => (one.paused = next));
	}

	function setTimer(seconds: number) {
		const held = seconds > 0 ? seconds : null;
		acting.forEach((one) => (one.timerSeconds = held));
	}

	function repeatNext() {
		const next = nextLoopMode(cell.endBehaviour);
		acting.forEach((one) => (one.endBehaviour = next));
	}

	function markNext() {
		if (cell.playing === null) return;
		cell.loop.mark(cell.playing.id, position);
	}

	const abLabel = $derived(
		still ? "You can't loop a picture" : mine ? cell.loop.nextAction : 'Set the loop start'
	);

	let saving = $state(false);

	const savable = $derived(!still && mine && cell.loop.running && !saving);

	const saveLabel = $derived(
		savable
			? ACTS.saveLoop
			: saving
				? 'Saving the Loop'
				: still
					? "You can't loop a picture"
					: 'Set the start and end of a loop to save it'
	);

	async function saveLoop() {
		const file = cell.playing;
		const from = cell.loop.a;
		const to = cell.loop.b;
		if (!savable || file === null || from === null || to === null) return;
		saving = true;
		const startMs = Math.round(from * 1000);
		const endMs = Math.round(to * 1000);
		const cut = await clipTheStretch(file.id, startMs, endMs - startMs, { asLoop: true });
		saving = false;
		toasts.show(cut.made ? 'Saving the part you marked as a Loop' : cut.because, {
			tone: cut.made ? 'success' : 'error'
		});
	}

	const rungs = $derived(cell.plan?.qualities ?? []);
	const watchingAt = $derived(cell.quality?.url ?? cell.plan?.url);

	const choosable = $derived(rungs.length > 1);
	const qualityLabel = $derived(
		choosable
			? ACTS.quality
			: still
				? 'Pictures and GIFs only have one quality'
				: 'This file only has one quality'
	);

	function pickQuality(quality: Quality) {
		cell.changeQuality?.(quality);
	}

	function openBelow(which: 'facts' | 'timer' | 'quality' | null) {
		cell.factsOpen = which === 'facts';
		cell.timing = which === 'timer';
		cell.qualityOpen = which === 'quality';
	}
</script>

<PlayerBar
	{position}
	{duration}
	sheet={strip}
	sheetUrl={cell.playing ? spriteUrl({ id: cell.playing.id, art: cell.playing.art }) : null}
	pointA={mine ? cell.loop.a : null}
	pointB={mine ? cell.loop.b : null}
	{onseek}
	onmark={(which, seconds) => cell.loop.moveTo(which, Math.min(Math.max(seconds, 0), duration))}
	scrubberLabel="Position in cell {number}"
	seekable={!still}
	sound={!still}
	soundWhy={still ? NO_SOUND : undefined}
	{timed}
	playing={!held}
	onplay={togglePlay}
	onback={goesBack ? () => acting.forEach((one) => void one.back()) : undefined}
	onforward={() => acting.forEach((one) => void one.advance())}
	backLabel={verb(ACTS.previous)}
	forwardLabel={verb(ACTS.next)}
	keyboard="theater"
	variant="theater"
	muted={silent}
	volume={cell.volume}
	onmute={() => wall.setMuted(actingAt, !silent)}
	onvolume={(level) => acting.forEach((one) => (one.volume = level))}
	onhold={(event) => frame?.hold(event)}
	onrelease={() => frame?.wake()}
	onaim={aim}
	lead={picker}
	{tray}
	{below}
	trailing={filled ? trailing : undefined}
/>

{#snippet trailing()}
	<Separator vertical />

	<Tooltip
		label={mini.wall ? ACTS.fullSize : ACTS.miniPlayer}
		shortcut={keyOf(mini.wall ? 'fullSize' : 'miniPlayer', 'theater')}
	>
		<Button
			tone="ghost"
			icon="picture_in_picture"
			aria-label={mini.wall ? ACTS.fullSize : ACTS.miniPlayer}
			pressed={mini.wall}
			onclick={toCorner}
		/>
	</Tooltip>

	<Tooltip
		label={stage.filling ? ACTS.leaveFullScreen : ACTS.fullScreen}
		shortcut={keyOf(stage.filling ? 'leaveFullScreen' : 'fullScreen', 'theater')}
	>
		<Button
			tone="ghost"
			icon={stage.filling ? 'fullscreen_exit' : 'fullscreen'}
			aria-label={stage.filling ? ACTS.leaveFullScreen : ACTS.fullScreen}
			pressed={stage.filling}
			onclick={() => stage.toggle()}
		/>
	</Tooltip>
{/snippet}

{#snippet tray()}
	<ClipButton
		of={cell.playing?.id ?? null}
		playhead={() => position}
		unclippable={still ? 'You can only clip videos' : null}
		portalTo={stage.whatFillsTheWindow}
	/>
	<ScreenshotButton
		of={cell.playing?.id ?? null}
		video={pictured?.video ?? null}
		still={pictured?.still ?? null}
		stage={pictured?.stage ?? null}
		portalTo={stage.whatFillsTheWindow}
	/>
	<Hint
		heading={still ? 'Set the loop start' : abLabel}
		sentence={still ? sentenceOf(abLabel) : ''}
		placement="top"
	>
		<Button
			{...aims}
			tone="ghost"
			icon="all_inclusive"
			aria-label={abLabel}
			pressed={!still && mine && cell.loop.running}
			disabled={still}
			onclick={markNext}
		/>
	</Hint>

	<Hint
		heading={ACTS.saveLoop}
		sentence={savable ? LOOP_SAVES : sentenceOf(saveLabel)}
		placement="top"
	>
		<Button
			{...aims}
			tone="ghost"
			icon="bookmark_add"
			aria-label={saveLabel}
			disabled={!savable}
			onclick={saveLoop}
		/>
	</Hint>

	<Tooltip label={ACTS.randomize} placement="top">
		<Button
			{...aims}
			tone="ghost"
			icon="casino"
			aria-label={verb(ACTS.randomize)}
			onclick={() => acting.forEach((one) => void one.somethingElse())}
		/>
	</Tooltip>

	<Tooltip label={loopModeLabel(cell.endBehaviour)} placement="top">
		<Button
			{...aims}
			tone="ghost"
			icon={loopModeIcon(cell.endBehaviour)}
			aria-label={loopModeLabel(cell.endBehaviour)}
			pressed={loopRepeats(cell.endBehaviour)}
			onclick={repeatNext}
		/>
	</Tooltip>
	<Tooltip label={ACTS.shuffle} shortcut={keyOf('shuffle', 'theater')} placement="top">
		<Button
			{...aims}
			tone="ghost"
			icon="shuffle"
			aria-label={verb(ACTS.shuffle)}
			pressed={cell.ordering === 'shuffle'}
			onclick={() => pressShuffle(acting, cell.ordering === 'shuffle')}
		/>
	</Tooltip>

	<Hint
		heading={ACTS.quality}
		sentence={choosable ? QUALITY_CHOOSES : sentenceOf(qualityLabel)}
		placement="top"
	>
		<Button
			{...aims}
			tone="ghost"
			icon="video_settings"
			aria-label={qualityLabel}
			disabled={!choosable}
			pressed={choosable && cell.qualityOpen}
			onclick={() => openBelow(cell.qualityOpen ? null : 'quality')}
		/>
	</Hint>

	<Tooltip label={ACTS.stats} placement="top">
		<Button
			{...aims}
			tone="ghost"
			icon="cognition_2"
			aria-label={ACTS.stats}
			pressed={cell.factsOpen}
			onclick={() => openBelow(cell.factsOpen ? null : 'facts')}
		/>
	</Tooltip>

	<Hint heading="Hear only this cell" sentence={still ? sentenceOf(NO_SOUND) : ''} placement="top">
		<Button
			{...aims}
			tone="ghost"
			icon="hearing"
			aria-label={still ? NO_SOUND : `Hear only cell ${number}`}
			disabled={still}
			onclick={() => wall.solo(index)}
		/>
	</Hint>

	{#each MEDIA_KINDS as kind (kind)}
		<Tooltip label={MEDIA_KIND_LABELS[kind]} placement="top">
			<Button
				{...aims}
				tone="ghost"
				icon={kind === 'video_gif' ? 'videocam' : 'video_camera_back_add'}
				aria-label={MEDIA_KIND_LABELS[kind]}
				pressed={cell.kindPlayed === kind}
				onclick={() => acting.forEach((one) => one.playOnly(kind))}
			/>
		</Tooltip>
	{/each}

	<Tooltip label="Play the next file after" placement="top">
		<Button
			{...aims}
			tone="ghost"
			icon="timer"
			aria-label="How long cell {number} shows a file"
			pressed={cell.timing || cell.timerSeconds !== null}
			aria-expanded={cell.timing}
			onclick={() => openBelow(cell.timing ? null : 'timer')}
		/>
	</Tooltip>
{/snippet}

{#snippet below()}
	{#if cell.qualityOpen && choosable}
		<div
			role="presentation"
			onpointerenter={(event) => frame?.hold(event)}
			onpointermove={(event) => frame?.hold(event)}
			onpointerleave={() => frame?.wake()}
		>
			<BarPanel row label={ACTS.quality}>
				{#each rungs as rung (rung.url)}
					<Button tone="ghost" pressed={watchingAt === rung.url} onclick={() => pickQuality(rung)}>
						{rung.label}{rung.detail ? ` (${rung.detail})` : ''}
					</Button>
				{/each}
			</BarPanel>
		</div>
	{/if}

	{#if cell.timing}
		<div
			class="cell-settings"
			role="group"
			aria-label="How long cell {number} shows a file"
			onpointerenter={(event) => frame?.hold(event)}
			onpointermove={(event) => frame?.hold(event)}
			onpointerleave={() => frame?.wake()}
		>
			<label class="cell-setting">
				<span class="cell-icon-label">
					<Icon name="timer" size={20} label="Play the next file after" />
				</span>
				<NumberInput
					value={cell.timerSeconds ?? 0}
					min={0}
					max={3600}
					width={5}
					unit="sec"
					automatic="No timer"
					label="Seconds before cell {number} plays the next file"
					onchange={(next) => setTimer(next)}
				/>
			</label>
		</div>
	{/if}
{/snippet}

<style>
	:global(.cell-settings) {
		display: grid;
		grid-template-columns: auto auto;
		justify-self: start;
		align-items: center;
		gap: var(--space-2) var(--space-3);
		margin-block-start: var(--space-2);
		padding: var(--space-3);
		border-radius: var(--radius-md);
		background: var(--sift-surface-2);
	}

	:global(.cell-setting) {
		display: contents;
		color: var(--sift-ink-2);
		font: var(--text-label);
	}

	:global(.cell-icon-label) {
		display: inline-flex;
		align-items: center;
		color: var(--sift-ink-2);
	}
</style>
