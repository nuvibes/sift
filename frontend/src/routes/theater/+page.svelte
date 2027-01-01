<script lang="ts">
	/* WHY NOT FRAMED: the frame's body is a scrolling region with a foot of `--page-pad` under it, and this screen needs neither. */

	import { editingCell, narrowingFor, narrowingName } from '$lib/theater/narrowing';
	import { onDestroy, onMount } from 'svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import { WIDER_WINDOW_TITLE } from '$lib/shell/wider-window';
	import CellChoice from '$lib/components/theater/CellChoice.svelte';
	import TheaterWall from '$lib/components/theater/TheaterWall.svelte';
	import Shortcuts from '$lib/components/theater/Shortcuts.svelte';
	import TheaterTools from '$lib/components/theater/TheaterTools.svelte';
	import PresetsPanel from '$lib/components/theater/PresetsPanel.svelte';
	import SaveLayout from '$lib/components/theater/SaveLayout.svelte';
	import { screenBar, type Narrowing } from '$lib/components/shell/screen-bar.svelte';
	import LayoutGlyph from '$lib/components/theater/LayoutGlyph.svelte';
	import { LAYOUTS, layout, type LayoutId } from '$lib/theater/layouts';
	import { stage } from '$lib/components/shell/stage.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { mini } from '$lib/player/mini.svelte';
	import { ACTS, keyOf } from '$lib/player/acts';
	import { wallChrome } from '$lib/theater/chrome.svelte';
	import { vault } from '$lib/shell/vault.svelte';
	import { toCorner } from '$lib/theater/corner';
	import {
		applyOrder,
		CELL_DEFAULT_ORDER,
		cellOrders,
		NO_CELL_TO_ORDER
	} from '$lib/theater/orders';
	import { showing } from '$lib/theater/wall.svelte';
	import { presets } from '$lib/theater/presets.svelte';
	import { page } from '$app/state';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import {
		matches,
		pressed,
		shortcut,
		type Actions,
		type Asked,
		type TheaterAction
	} from '$lib/shell/shortcuts';
	import { screenOffer } from '$lib/remote/offer.svelte';
	import { wallPresses, wallState } from '$lib/remote/wall-remote';
	import {
		loopModeAt,
		loopModeIcon,
		loopModeLabel,
		nextLoopMode,
		loopRepeats
	} from '$lib/player/loop-modes';
	import { SKIP_SECONDS } from '$lib/player/skip';
	import type { Cell } from '$lib/theater/cell.svelte';
	import {
		muteEcho,
		noteEcho,
		rateWords,
		skipEcho,
		volumeEcho,
		type CellEcho,
		type Echo
	} from '$lib/theater/echoes';
	import { tapHold } from '$lib/theater/taps';

	const wall = showing.ensure();

	const roomy = $derived(!phoneWidth.yes);

	const PHONE_REFUSAL = "Theater doesn't fit on this screen. Open it on a computer or tablet.";
	let wasUnlocked = vault.unlocked;

	const mine = Symbol('theater-screen');

	const editing = $derived(editingCell(wall));

	const orders = $derived(
		cellOrders(wall.cells[editing]?.sort ?? null, wall.cells[editing]?.source ?? '')
	);

	const narrowing: Narrowing = narrowingFor(wall);

	$effect(() => {
		if (!roomy) {
			screenBar.publish(mine, {});
			return;
		}
		screenBar.publish(mine, {
			filterable: true,
			narrowing,
			narrowingLead: whichCell,
			besideTheName: stage.filling ? wallVerbs : undefined,
			narrowingName: narrowingName(wall),
			sorts: wall.addressed.length > 0 ? orders : NO_CELL_TO_ORDER,
			sort: wall.cells[editing]?.sort ?? CELL_DEFAULT_ORDER,
			onSort: (next) => applyOrder(wall.addressed, next),
			resizable: 'Choose a layout to change the size of the cells',
			playable: true,
			playing: !wall.paused,
			playLabel: wall.paused ? ACTS.playEverything : ACTS.pauseEverything,
			playShortcut: keyOf(wall.paused ? 'playEverything' : 'pauseEverything', 'theater'),
			onPlay: () => wall.togglePause(),
			menus: [
				{
					id: 'layout',
					icon: 'view_array',
					label: 'Choose layout',
					options: LAYOUTS.map((one) => ({
						value: one.id,
						label: one.label,
						tooltip: one.tooltip
					})),
					preview: layoutPicture,
					value: wall.layout ?? 'side_by_side_by_side',
					onChoose: (next) => wall.setLayout(next as LayoutId)
				}
			],
			topExtra: tools,
			quiet: !wallChrome.up,
			panels: [
				{
					id: 'presets',
					icon: 'table_view',
					label: 'Saved Layouts',
					content: PresetsPanel,
					lead: true
				},
				{
					id: 'keys',
					icon: 'keyboard',
					label: 'Keyboard shortcuts',
					content: Shortcuts,
					atTheTop: true
				}
			]
		});
	});

	$effect(() => () => screenBar.release(mine));

	$effect(() => {
		const unlocked = vault.unlocked;
		if (unlocked === wasUnlocked) return;
		wasUnlocked = unlocked;
		if (!mini.wall) wall.vaultChanged(!unlocked);
	});

	$effect(() => {
		const heard = wall.heard;
		const cell = heard === null ? null : wall.all[heard];
		const showing = cell?.playing ?? null;
		if (!('mediaSession' in navigator)) return;
		navigator.mediaSession.metadata =
			showing === null
				? null
				: new MediaMetadata({ title: cell?.title ?? 'Theater', artist: 'Theater' });
		return () => (navigator.mediaSession.metadata = null);
	});

	whenChanged(settingChanges, () => void wall.open());

	onMount(() => {
		void wall.open().then(openAddressedWall);
		window.addEventListener('keydown', key);
		window.addEventListener('keyup', letGo);
		window.addEventListener('blur', lostTheKeyboard);
		return () => {
			window.removeEventListener('keydown', key);
			window.removeEventListener('keyup', letGo);
			window.removeEventListener('blur', lostTheKeyboard);
			numbers.cancel();
		};
	});

	async function openAddressedWall(): Promise<void> {
		const id = page.url.searchParams.get('wall');
		if (!id) return;
		try {
			const kept = await presets.byId(id);
			if (kept) wall.adopt(kept);
			else toasts.show("That Saved Layout doesn't exist anymore", { tone: 'error' });
		} catch (error) {
			toasts.show("Sift couldn't load your Saved Layouts", { tone: 'error', failure: error });
		}
	}

	onDestroy(() => showing.drop(mini.wall));

	function fullscreen() {
		stage.toggle();
	}

	let holdingM = false;
	let usedM = false;

	const VOLUME_STEP = 10;
	const VOLUME_NUDGE = 2;

	function acting() {
		return wall.addressed;
	}

	const echoes = $state<Record<string, CellEcho>>({});

	function echo(cells: readonly Cell[], said: Echo): void {
		noteEcho(
			echoes,
			cells.map((cell) => cell.key),
			said
		);
	}

	function here() {
		return wall.cells[Math.min(wall.focused, wall.cells.length - 1)];
	}

	function louder(by: number) {
		const cells = acting();
		if (cells.length === 0) return;
		const before = cells[0].volume;
		for (const cell of cells) {
			cell.volume = Math.min(100, Math.max(0, cell.volume + by));
		}
		const now = cells[0].volume;
		echo(cells, volumeEcho(before, now));
	}

	function skip(by: number) {
		const moved: Cell[] = [];
		for (const cell of acting()) {
			if (cell.seek === null) continue;
			const wanted = cell.position + by;
			cell.seek(Math.min(cell.duration || wanted, Math.max(0, wanted)));
			moved.push(cell);
		}
		echo(moved, skipEcho(by));
	}

	async function stepOn(cell: Cell): Promise<void> {
		await cell.advance();
		echo([cell], { icon: 'skip_next', label: 'Next' });
	}

	async function stepBack(cell: Cell): Promise<void> {
		if (!cell.hasBack) {
			echo([cell], { icon: 'skip_previous', label: 'This is the first file', muted: true });
			return;
		}
		await cell.back();
		echo([cell], { icon: 'skip_previous', label: 'Previous' });
	}

	const SLOW_RATE = 0.5;
	const FAST_RATE = 2;
	const FASTER_RATE = 4;
	const FASTER_AFTER_MS = 2000;
	const REWIND_RATE = 2;
	const REWIND_TICK_MS = 100;

	let held: { cells: Cell[]; rates: number[]; rewinding: boolean } | null = null;
	let fasterTimer: ReturnType<typeof setTimeout> | undefined;
	let rewindTimer: ReturnType<typeof setInterval> | undefined;
	let rewoundTo: number[] = [];
	let rewoundAt = 0;

	function cellsFor(key: string): Cell[] {
		const wanted = Number(key) - 1;
		const cell = wall.cells[wanted];
		return wanted >= 0 && cell ? [cell] : [];
	}

	function holdRate(cells: Cell[], rate: number, said: Echo): void {
		held = { cells, rates: cells.map((cell) => cell.rate), rewinding: false };
		for (const cell of cells) cell.rate = rate;
		echo(cells, said);
	}

	function rewind(cells: Cell[]): void {
		const moving = cells.filter((cell) => cell.seek !== null);
		if (moving.length === 0) return;
		held = { cells: moving, rates: moving.map((cell) => cell.rate), rewinding: true };
		rewoundTo = moving.map((cell) => cell.position);
		rewoundAt = performance.now();
		rewindTimer = setInterval(() => {
			const now = performance.now();
			const by = ((now - rewoundAt) / 1000) * REWIND_RATE;
			rewoundAt = now;
			moving.forEach((cell, at) => {
				rewoundTo[at] = Math.max(0, rewoundTo[at] - by);
				cell.seek?.(rewoundTo[at]);
			});
		}, REWIND_TICK_MS);
		echo(moving, { icon: 'fast_rewind', label: 'Rewinding', detail: rateWords(REWIND_RATE) });
	}

	function letGoOfTheHold(): void {
		clearTimeout(fasterTimer);
		fasterTimer = undefined;
		clearInterval(rewindTimer);
		rewindTimer = undefined;
		rewoundTo = [];
		if (held === null) return;
		const { cells, rates, rewinding } = held;
		held = null;
		cells.forEach((cell, at) => (cell.rate = rates[at]));
		echo(cells, {
			icon: 'play_arrow',
			label: rewinding ? 'Playing' : 'Normal speed',
			detail: rateWords(rates[0] ?? 1)
		});
	}

	const numbers = tapHold({
		tap(run) {
			const cells = cellsFor(run.key);
			if (run.count === 2) cells.forEach((cell) => void stepOn(cell));
			if (run.count === 3) cells.forEach((cell) => void stepBack(cell));
		},
		hold(run) {
			const cells = cellsFor(run.key);
			if (cells.length === 0) return;
			if (run.count === 1) {
				holdRate(cells, SLOW_RATE, {
					icon: 'slow_motion_video',
					label: 'Slow motion',
					detail: rateWords(SLOW_RATE)
				});
				return;
			}
			if (run.count === 2) {
				holdRate(cells, FAST_RATE, {
					icon: 'fast_forward',
					label: 'Faster',
					detail: rateWords(FAST_RATE)
				});
				fasterTimer = setTimeout(() => {
					if (held === null) return;
					for (const cell of held.cells) cell.rate = FASTER_RATE;
					echo(held.cells, {
						icon: 'fast_forward',
						label: 'Faster',
						detail: rateWords(FASTER_RATE)
					});
				}, FASTER_AFTER_MS);
				return;
			}
			if (run.count === 3) rewind(cells);
		},
		release() {
			letGoOfTheHold();
		}
	});

	function lostTheKeyboard(): void {
		numbers.cancel();
	}

	function letGo(event: KeyboardEvent) {
		numbers.up(event.key);
		if (!shortcut('theater.mute').keys.includes(event.key)) return;
		holdingM = false;
		if (usedM || !matches(event, 'theater.mute')) return;
		const cell = wall.cells[Math.min(wall.focused, wall.cells.length - 1)];
		const silent = !(cell?.muted ?? true);
		wall.setMuted(wall.addressedAt, silent);
		echo(wall.addressed, muteEcho(silent));
	}

	const actions: Actions<TheaterAction> = {
		'theater.cell': ({ key, value }) => {
			if (key === null) {
				if (value === null || value >= wall.cells.length) return false;
				wall.chooseByNumber(value);
				return true;
			}
			const wanted = Number(key.key) - 1;
			if (wanted >= wall.cells.length) return false;
			numbers.down(key.key, key.repeat);
			if (!key.repeat) wall.chooseByNumber(wanted);
			return true;
		},
		'theater.everyCell': () => {
			wall.focusEvery();
			return true;
		},
		'theater.selectAll': () => {
			wall.focusEvery();
			return true;
		},
		'theater.muteAll': ({ key, value }) => {
			if (key === null && value !== null && wall.masterMuted === (value === 1)) return true;
			wall.toggleMaster();
			echo(wall.cells, {
				icon: wall.masterMuted ? 'volume_off' : 'volume_up',
				label: wall.masterMuted ? 'Everything muted' : 'Everything unmuted',
				muted: wall.masterMuted
			});
			return true;
		},
		'theater.mute': ({ key, value }) => {
			if (key === null) {
				if (value === null) return false;
				wall.setMuted(wall.addressedAt, value === 1);
				return true;
			}
			if (!key.repeat) {
				holdingM = true;
				usedM = false;
			}
			return true;
		},
		'theater.louder': (asked) => louderWhileM(asked, VOLUME_STEP),
		'theater.quieter': (asked) => louderWhileM(asked, -VOLUME_STEP),
		'theater.louderABit': (asked) => louderWhileM(asked, VOLUME_NUDGE),
		'theater.quieterABit': (asked) => louderWhileM(asked, -VOLUME_NUDGE),
		'theater.previous': () => {
			acting().forEach((cell) => void stepBack(cell));
			return true;
		},
		'theater.next': () => {
			acting().forEach((cell) => void stepOn(cell));
			return true;
		},
		'theater.back': () => {
			skip(-SKIP_SECONDS);
			return true;
		},
		'theater.forward': () => {
			skip(SKIP_SECONDS);
			return true;
		},
		'theater.pauseAll': ({ key, value }) => {
			if (key === null && value !== null && wall.paused === (value === 1)) return true;
			wall.togglePause();
			echo(wall.cells, {
				icon: wall.paused ? 'pause' : 'play_arrow',
				label: wall.paused ? 'Everything paused' : 'Everything playing',
				muted: wall.paused
			});
			return true;
		},
		'theater.pause': ({ key, value }) => {
			const cells = acting();
			if (cells.length === 0) return true;
			const held = wall.paused || cells[0].paused;
			if (key === null && value !== null && held === (value === 1)) return true;
			if (wall.paused) {
				wall.togglePause();
				return true;
			}
			const next = !cells[0].paused;
			cells.forEach((cell) => (cell.paused = next));
			echo(cells, {
				icon: next ? 'pause' : 'play_arrow',
				label: next ? 'Paused' : 'Playing',
				muted: next
			});
			return true;
		},
		'theater.repeat': ({ key, value }) => {
			const cells = acting();
			if (cells.length === 0) return true;
			const wanted = key === null ? loopModeAt(value) : null;
			if (key === null && wanted === null) return false;
			const next = wanted ?? nextLoopMode(cells[0].endBehaviour);
			cells.forEach((cell) => (cell.endBehaviour = next));
			echo(cells, {
				icon: loopModeIcon(next),
				label: loopModeLabel(next),
				muted: !loopRepeats(next)
			});
			return true;
		},
		'theater.loop': () => {
			const cell = here();
			if (cell?.playing?.media_type !== 'video') return true;
			cell.loop.mark(cell.playing.id, cell.position);
			echo([cell], {
				icon: 'all_inclusive',
				label:
					cell.loop.a === null ? 'Loop cleared' : cell.loop.b === null ? 'Loop start' : 'Loop end',
				muted: !cell.loop.running
			});
			return true;
		},
		'theater.fill': () => {
			fullscreen();
			return true;
		},
		'theater.corner': () => {
			toCorner();
			return true;
		},
		'theater.keys': () => {
			screenBar.toggle('keys');
			return true;
		},
		...wallPresses(wall)
	};

	function louderWhileM({ key }: Asked, by: number): boolean {
		if (key === null || !holdingM) return false;
		usedM = true;
		louder(by);
		return true;
	}

	onMount(() =>
		screenOffer.offer({
			kind: 'theater',
			actions,
			state: () => {
				const cell = here();
				return {
					playing: !wall.paused,
					position: cell?.position ?? 0,
					length: cell && cell.duration > 0 ? cell.duration : null,
					file: cell?.playing?.id ?? null,
					volume: cell?.volume ?? 0,
					muted: wall.masterMuted,
					cells: wall.cells.length,
					focused: wall.cells.length > 0 ? Math.min(wall.focused, wall.cells.length - 1) : null,
					...wallState(wall)
				};
			}
		})
	);

	function key(event: KeyboardEvent) {
		if (pressed(event, actions)) return;
		if (matches(event, 'app.dismiss')) {
			if (stage.filling || screenBar.open === null) return;
			event.preventDefault();
			screenBar.close();
		}
	}
</script>

{#snippet tools()}
	<TheaterTools />
{/snippet}

{#snippet whichCell()}
	<CellChoice />
{/snippet}

{#snippet wallVerbs()}
	<TheaterTools pauseToo />
{/snippet}

{#snippet layoutPicture(option: { value: string; label: string })}
	<LayoutGlyph shape={layout(option.value)} />
{/snippet}

<svelte:head><title>Theater</title></svelte:head>

<section class="screen">
	{#if !stage.filling && !mini.wall && !wallChrome.up}
		<span class="handle" aria-hidden="true">
			<Icon name="expand_circle_up" size={20} />
		</span>
	{/if}
	{#if !stage.filling}
		<PageHeader title="Theater" icon="interactive_space" inset />
	{/if}

	{#if !roomy}
		<Empty scope="page" title={WIDER_WINDOW_TITLE}>{PHONE_REFUSAL}</Empty>
	{:else}
		<div class="stalls" class:filled={stage.filling}>
			{#if mini.wall}
				<p class="narrow">Theater is playing in the mini player. Close it to watch here again.</p>
			{:else}
				<TheaterWall {wall} onfullscreen={fullscreen} {echoes} />
			{/if}
		</div>
	{/if}
</section>

<SaveLayout />

<style>
	.screen {
		position: relative;
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		block-size: 100%;
		min-block-size: 0;
	}

	.handle {
		position: absolute;
		inset-block-end: 0;
		inset-inline-start: 50%;
		translate: -50% 0;
		display: flex;
		align-items: center;
		justify-content: center;
		inline-size: 102px;
		block-size: var(--page-pad);
		overflow: hidden;
		border: 1px solid var(--sift-line);
		border-block-end: none;
		border-start-start-radius: var(--radius-full);
		border-start-end-radius: var(--radius-full);
		background: var(--sift-scrim);
		backdrop-filter: blur(var(--blur-glass));
		color: var(--sift-ink-3);
		pointer-events: none;
		z-index: 2;
	}

	.stalls {
		display: flex;
		flex-direction: column;
		min-block-size: 0;
		flex: 1;
		padding-inline: var(--page-pad);
		padding-block-end: var(--page-pad);
	}

	.stalls > :global(.wall) {
		overflow: hidden;
		border-radius: var(--radius-lg);
	}

	.stalls.filled {
		padding: 0;
	}

	.stalls.filled > :global(.wall) {
		border-radius: 0;
	}

	.narrow {
		margin: var(--space-6) auto;
		max-inline-size: 40ch;
		color: var(--sift-ink-2);
		font: var(--text-body);
		text-align: center;
	}
</style>
