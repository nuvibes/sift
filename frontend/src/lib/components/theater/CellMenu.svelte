<script lang="ts">
	/* DRESSED BY: .ui-menu (ContextMenu owns the surface these rows are drawn on, and
	   ContextMenuItem owns the row: this file declares what the rows SAY and hands them over). */

	/*
	 * Everything a cell can be told to do, as rows for the app's one `ContextMenu`, portalled into
	 * the fullscreen box so it is painted there. No control sits on a cell, so this is where a cell's
	 * own controls are found; the three most pressed come first.
	 */
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import { FileVerbs, Selection, VerbMenuItems } from '$lib/components/common';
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
		/** Fill the window with the wall, as a double press on the cell does. */
		onfullscreen?: () => void;
	}

	let { wall, cell, index, onpick, ontimer, onfullscreen }: Props = $props();

	const silent = $derived(wall.masterMuted || cell.muted);
	const held = $derived(cell.paused || wall.paused);

	/* Save is the shared verb, through `FileVerbs`: the browser's own menu is refused on a cell. */
	const playing = $derived(cell.playing);

	/* Where a cell's file can be put, from the same declaration every menu grows it from. */
	const nothingPicked = new Selection();

	const showing = $derived(playing ? [playing] : []);

	/*
	 * The cell's copy moves on write, guarded on the id since the run advances
	 * (`Surroundings.setState`).
	 */
	function remember(id: string, state: OpinionPatch): void {
		const file = cell.playing;
		if (!file || file.id !== id) return;
		file.favorite = state.favorite;
		file.rating = state.rating;
	}

	/* The file's name, through `copyText`, with a toast since the menu closes on the press. */
	const filename = $derived(playing?.original_filename?.trim() ?? '');

	/* The loop's ends, as the bar's mark does: set at where the cell is playing now. */
	const mine = $derived(playing !== null && cell.loop.owns(playing.id));
	const markLabel = $derived(mine ? cell.loop.nextAction : 'Set the loop start');

	function markNext(): void {
		if (cell.playing !== null) cell.loop.mark(cell.playing.id, cell.position);
	}

	/* Offered once both ends are marked, as the bar's Save as Loop is pressable then. */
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

	/* Clip, Screenshot and Quality: the drawer's own acts on this cell, offered while they apply. */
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
		if (await copyText(name)) toasts.show('File name copied', { tone: 'success' });
		// Nothing landed, and silence would read as it having worked.
		else toasts.show("Sift couldn't copy the file name", { tone: 'error' });
	}
</script>

<!-- The three most pressed, then transport, sound, what the cell plays, the file, the wall. -->
<ContextMenuGroup>
	<ContextMenuItem
		label={ACTS.randomize}
		icon="casino"
		note="The next file at random"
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
			// The wall's own hold wins over a cell's: pressing play while everything is stopped means
			// start, and starting one cell out of a stopped wall is not a thing to guess at.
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

<!-- The bar's drawer, for a cell nobody has chosen yet: the end, the order, the loop, the facts. -->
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
				checked={cell.mediaKind === kind}
				oneOf
				onselect={() => {
					cell.mediaKind = kind;
					void cell.restart();
				}}
			/>
		{/each}
	</ContextMenuItem>
	<!-- A submenu: a run of near-identical rows belongs under the one thing they share. -->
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
					<!-- The declared door, drawn by the one renderer every Add to uses. -->
					<VerbMenuItems verbs={[addTo]} ids={on} subjectId={playing.id} />
				{/if}
				<ContextMenuItem
					label="Copy file name"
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

<!-- Growing the wall from the cell's own menu; dimmed at the largest layout rather than hidden. -->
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
