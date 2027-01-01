<script lang="ts">
	/* DRESSED BY: .ui-menu (ContextMenu owns the surface these rows are drawn on, and */

	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import FileVerbs from '$lib/components/common/FileVerbs.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import { copyText } from '$lib/shell/clipboard';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { ASPECTS } from '$lib/theater/aspects';
	import type { Cell } from '$lib/theater/cell.svelte';
	import type { OpinionPatch } from '$lib/library/changes.svelte';
	import type { Wall } from '$lib/theater/wall.svelte';
	import { NOTHING_BEFORE } from '$lib/components/player/Transport.svelte';
	import { ACTS } from '$lib/player/acts';
	import { loopModeIcon, loopModeLabel, nextLoopMode } from '$lib/player/loop-modes';
	import { MEDIA_KINDS } from '$lib/theater/cell.svelte';
	import { MEDIA_KIND_LABELS } from '$lib/theater/wall.svelte';
	import { pressShuffle } from '$lib/theater/orders';
	import { stage } from '$lib/components/shell/stage.svelte';
	import { clipTheStretch } from '$lib/edit/edit.svelte';
	import {
		LAST_SECONDS,
		SHOT_LABELS,
		keepTheLast,
		shotsOffered,
		takeShot,
		type Shot
	} from '$lib/player/snapshot';
	import { GREYED } from '$lib/tips/greyed';
	import { sentenceOf } from '$lib/tips/hints';

	interface Props {
		wall: Wall;
		cell: Cell;
		index: number;
		onpick: () => void;
		ontimer: () => void;
		onfullscreen?: () => void;
	}

	let { wall, cell, index, onpick, ontimer, onfullscreen }: Props = $props();

	const silent = $derived(wall.masterMuted || cell.muted);
	const held = $derived(cell.paused || wall.paused);

	const playing = $derived(cell.playing);

	const nothingPicked = new Selection();

	const showing = $derived(playing ? [playing] : []);

	function remember(id: string, state: OpinionPatch): void {
		const file = cell.playing;
		if (!file || file.id !== id) return;
		file.favorite = state.favorite;
		file.rating = state.rating;
	}

	const filename = $derived(playing?.original_filename?.trim() ?? '');

	const mine = $derived(playing !== null && cell.loop.owns(playing.id));
	const markLabel = $derived(mine ? cell.loop.nextAction : 'Set the loop start');

	function markNext(): void {
		if (cell.playing !== null) cell.loop.mark(cell.playing.id, cell.position);
	}

	const savable = $derived(mine && cell.loop.running);

	async function saveLoop(): Promise<void> {
		const from = cell.loop.a;
		const to = cell.loop.b;
		if (playing === null || from === null || to === null) return;
		const startMs = Math.round(from * 1000);
		const cut = await clipTheStretch(playing.id, startMs, Math.round(to * 1000) - startMs, {
			asLoop: true
		});
		toasts.show(cut.made ? 'Saving the part you marked as a Loop' : cut.because, {
			tone: cut.made ? 'success' : 'error'
		});
	}

	const clippable = $derived(playing?.media_type === 'video');
	const pictured = $derived(playing !== null && cell.shot !== null);
	const shots = shotsOffered();
	const rungs = $derived(cell.plan?.qualities ?? []);
	const watchingAt = $derived(cell.quality?.url ?? cell.plan?.url);

	function shoot(shot: Shot): void {
		const from = cell.shot?.();
		if (from) void takeShot(shot, { ...from, of: cell.playing?.id ?? null });
	}

	function fill(): void {
		wall.focus(index);
		if (stage.filling) stage.toggle();
		else onfullscreen?.();
	}

	async function copyFilename(name: string): Promise<void> {
		if (await copyText(name)) toasts.show('Filename copied', { tone: 'success' });
		else toasts.show("Sift couldn't copy the filename", { tone: 'error' });
	}
</script>

<ContextMenuGroup>
	<ContextMenuItem
		label={ACTS.randomize}
		icon="casino"
		note="Choose a random file"
		onselect={() => void cell.somethingElse()}
	/>
	<ContextMenuItem label="Hear only this cell" icon="hearing" onselect={() => wall.solo(index)} />
	<ContextMenuItem
		label={stage.filling ? ACTS.leaveFullScreen : ACTS.fullScreen}
		icon={stage.filling ? 'fullscreen_exit' : 'fullscreen'}
		onselect={fill}
	/>
</ContextMenuGroup>

{#if clippable || pictured || rungs.length > 1}
	<ContextMenuGroup>
		{#if clippable && playing}
			{@const file = playing.id}
			<ContextMenuItem label={ACTS.clip} icon="content_cut">
				{#each LAST_SECONDS as seconds (seconds)}
					<ContextMenuItem
						label={`Last ${seconds} seconds`}
						onselect={() => void keepTheLast(file, cell.position, seconds)}
					/>
				{/each}
			</ContextMenuItem>
		{/if}
		{#if pictured && shots.length > 1}
			<ContextMenuItem label={ACTS.screenshot} icon="screenshot_region">
				{#each shots as shot (shot)}
					<ContextMenuItem label={SHOT_LABELS[shot]} onselect={() => shoot(shot)} />
				{/each}
			</ContextMenuItem>
		{:else if pictured}
			<ContextMenuItem
				label={ACTS.screenshot}
				icon="screenshot_region"
				onselect={() => shoot('frame')}
			/>
		{/if}
		{#if rungs.length > 1}
			<ContextMenuItem label={ACTS.quality} icon="video_settings">
				{#each rungs as rung (rung.url)}
					<ContextMenuItem
						label={rung.detail ? `${rung.label} (${rung.detail})` : rung.label}
						checked={watchingAt === rung.url}
						oneOf
						onselect={() => cell.changeQuality?.(rung)}
					/>
				{/each}
			</ContextMenuItem>
		{/if}
	</ContextMenuGroup>
{/if}

<ContextMenuGroup>
	<ContextMenuItem
		label={held ? ACTS.play : ACTS.pause}
		icon={held ? 'play_arrow' : 'pause'}
		onselect={() => {
			if (wall.paused) wall.togglePause();
			else cell.paused = !cell.paused;
		}}
	/>
	<ContextMenuItem
		label={ACTS.previous}
		icon="skip_previous"
		disabled={!cell.hasBack}
		why={cell.hasBack ? '' : sentenceOf(NOTHING_BEFORE)}
		onselect={() => void cell.back()}
	/>
	<ContextMenuItem label={ACTS.next} icon="skip_next" onselect={() => void cell.advance()} />
</ContextMenuGroup>

<ContextMenuGroup>
	<ContextMenuItem
		label={silent ? ACTS.unmute : ACTS.mute}
		icon={silent ? 'volume_off' : 'volume_up'}
		onselect={() => wall.toggleMute(index)}
	/>
</ContextMenuGroup>

<ContextMenuGroup>
	<ContextMenuItem
		label={loopModeLabel(nextLoopMode(cell.endBehaviour))}
		icon={loopModeIcon(nextLoopMode(cell.endBehaviour))}
		onselect={() => (cell.endBehaviour = nextLoopMode(cell.endBehaviour))}
	/>
	<ContextMenuItem
		label={ACTS.shuffle}
		icon="shuffle"
		checked={cell.ordering === 'shuffle'}
		onselect={() => pressShuffle([cell], cell.ordering === 'shuffle')}
	/>
	{#if playing?.media_type === 'video'}
		<ContextMenuItem label={markLabel} icon="all_inclusive" onselect={markNext} />
	{/if}
	{#if savable}
		<ContextMenuItem label={ACTS.saveLoop} icon="bookmark_add" onselect={() => void saveLoop()} />
	{/if}
	<ContextMenuItem
		label={ACTS.stats}
		icon="cognition_2"
		checked={cell.factsOpen}
		onselect={() => (cell.factsOpen = !cell.factsOpen)}
	/>
</ContextMenuGroup>

<ContextMenuGroup>
	<ContextMenuItem label="Play the next file after" icon="timer" onselect={ontimer} />
	<ContextMenuItem label="Media type" icon="videocam">
		{#each MEDIA_KINDS as kind (kind)}
			<ContextMenuItem
				label={MEDIA_KIND_LABELS[kind]}
				checked={cell.kindPlayed === kind}
				oneOf
				onselect={() => cell.playOnly(kind)}
			/>
		{/each}
	</ContextMenuItem>
	<ContextMenuItem label="Shape" icon="aspect_ratio">
		{#each ASPECTS as choice (choice.id)}
			<ContextMenuItem
				label={choice.label}
				icon={cell.aspect === choice.id ? 'check' : undefined}
				onselect={() => (cell.aspect = choice.id)}
			/>
		{/each}
	</ContextMenuItem>
	<ContextMenuItem label="Choose what this cell plays" icon="filter_alt" onselect={onpick} />
</ContextMenuGroup>

{#if playing}
	<FileVerbs items={showing} around={{ selection: nothingPicked, setState: remember }}>
		{#snippet children(verbs)}
			{@const on = [playing.id]}
			{@const all = verbs.menu(on, playing.id)}
			{@const save = all.find((one) => one.id === 'save')}
			{@const addTo = all.find((one) => one.id === 'add')}
			{@const rating = all.find((one) => one.id === 'rate')}
			<ContextMenuGroup>
				{#if addTo}
					<VerbMenuItems verbs={[addTo]} ids={on} subjectId={playing.id} />
				{/if}
				<ContextMenuItem
					label="Copy filename"
					icon="content_copy"
					disabled={filename === ''}
					why={filename === '' ? GREYED.noFilename : ''}
					onselect={() => void copyFilename(filename)}
				/>
				{#if rating}
					<VerbMenuItems verbs={[rating]} ids={on} subjectId={playing.id} />
				{/if}
				{#if save}
					<VerbMenuItems verbs={[save]} ids={on} subjectId={playing.id} />
				{/if}
			</ContextMenuGroup>
		{/snippet}
	</FileVerbs>
{/if}

<ContextMenuGroup>
	<ContextMenuItem
		label="Add a cell"
		icon="add"
		disabled={!wall.canGrow}
		why={wall.canGrow ? '' : GREYED.largestWall}
		onselect={() => wall.spawn()}
	/>

	<ContextMenuItem
		label="Duplicate cell"
		icon="file_copy"
		disabled={!wall.canGrow}
		why={wall.canGrow ? '' : GREYED.largestWall}
		onselect={() => wall.duplicate(index)}
	/>

	<ContextMenuItem
		label="Remove this cell"
		icon="close"
		disabled={!wall.canShrink}
		why={wall.canShrink ? '' : GREYED.onlyCell}
		onselect={() => wall.remove(index)}
	/>
</ContextMenuGroup>
