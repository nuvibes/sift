<script lang="ts">
	import { flushSync } from 'svelte';
	import CellView from './CellView.svelte';
	import StallBar, { LEAST_FOR_THE_BAR } from './StallBar.svelte';
	import TheaterStart from './TheaterStart.svelte';
	import type { CellEcho } from '$lib/theater/echoes';
	import { area, template } from '$lib/theater/layouts';
	import { feedGap, feedHeight } from '$lib/theater/fit';
	import { FILTERS_PANEL, screenBar } from '$lib/components/shell/screen-bar.svelte';
	import { EDGE_BAND, stage } from '$lib/components/shell/stage.svelte';
	import { mini } from '$lib/player/mini.svelte';
	import { AUDIBLE_MARK_MS, showing, type Wall } from '$lib/theater/wall.svelte';
	import { wallChrome } from '$lib/theater/chrome.svelte';
	import { beside, footOf } from '$lib/theater/beside.svelte';
	import { theaterAudioEnd } from '$lib/shell/interface-state.svelte';
	import { between, followEachFrame, screenChanges } from '$lib/components/player/motion';
	import { durationToken, easingToken, motion } from '$lib/shell/motion.svelte';
	import { matches } from '$lib/shell/shortcuts';
	import { guide } from '$lib/tips/guide.svelte';
	import { api, isMissing } from '$lib/api/client';
	import { arrivals, libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import { whileOutOfReach } from '$lib/player/out-of-reach.svelte';

	interface Props {
		wall: Wall;
		onfullscreen?: () => void;
		echoes?: Record<string, CellEcho>;
	}

	let { wall, onfullscreen, echoes = {} }: Props = $props();

	const grid = $derived(template(wall.shape));

	whenChanged(libraryChanges, () => {
		for (const cell of wall.cells) {
			const id = cell.playing?.id;
			if (id === undefined) continue;
			void api.get(`/assets/${id}`).catch((error) => {
				if (isMissing(error) && cell.playing?.id === id) void cell.advance();
			});
		}
	});
	whenChanged(arrivals, () => {
		for (const cell of wall.cells) if (cell.state === 'nothing_here') void cell.restart();
	});

	whileOutOfReach(
		() => wall.cells.some((cell) => cell.unreachable),
		() => wall.cells.forEach((cell) => void cell.lookAgain())
	);

	const EDGE = EDGE_BAND;

	const STEP = 16;

	const IDLE = 1500;

	let frame = $state<HTMLElement | null>(null);

	let stirred = $state(true);

	let atAnEdge = $state(false);

	let overTheBar = $state(false);

	let focusHeld = $state(false);

	let sentAway = $state(false);

	const BARS = '.stage-bar, .bar-row, .topbar, [data-beside-bar]';

	const OPENED = "[role='menu'], [role='listbox'], [role='dialog']";

	let quietAt: ReturnType<typeof setTimeout> | null = null;
	let edgeAt: ReturnType<typeof setTimeout> | null = null;

	function stir(event: PointerEvent | MouseEvent) {
		const box = frame?.getBoundingClientRect();
		overTheBar = event.target instanceof Element && event.target.closest(BARS) !== null;
		const near =
			overTheBar ||
			(box !== undefined &&
				(event.clientY - box.top <= EDGE || box.bottom - event.clientY <= BOTTOM));
		if (near) {
			atAnEdge = true;
			if (edgeAt !== null) clearTimeout(edgeAt);
			edgeAt = null;
		} else if (atAnEdge && edgeAt === null) {
			edgeAt = setTimeout(() => {
				atAnEdge = false;
				edgeAt = null;
			}, IDLE);
		}
		sentAway = false;
		stirred = true;
		if (quietAt !== null) clearTimeout(quietAt);
		quietAt = setTimeout(() => (stirred = false), IDLE);
	}

	function runDown() {
		if (edgeAt !== null) clearTimeout(edgeAt);
		edgeAt = setTimeout(() => {
			atAnEdge = false;
			edgeAt = null;
		}, IDLE);
		if (quietAt !== null) clearTimeout(quietAt);
		quietAt = setTimeout(() => (stirred = false), IDLE);
	}

	function settle() {
		overTheBar = false;
		runDown();
	}

	function raise() {
		sentAway = false;
		atAnEdge = true;
		stirred = true;
		runDown();
	}

	function keyed(event: KeyboardEvent) {
		if (matches(event, 'theater.fill')) return;
		if (!matches(event, 'stage.toggleBar')) return raise();
		event.preventDefault();
		if (chromeUp) sentAway = true;
		else raise();
	}

	function focusMoved(event: FocusEvent) {
		const at = event.type === 'focusin' ? event.target : event.relatedTarget;
		const into = at instanceof Element ? at : null;
		// quirk: A browser fires focusout as a focused control is taken out of the page, inside Svelte's own update
		queueMicrotask(() => {
			if (into?.closest(BARS)) focusHeld = true;
			else if (focusHeld && into?.closest(OPENED) && !frame?.contains(into)) return;
			else if (focusHeld && (event.type === 'focusin' || into === null)) {
				focusHeld = false;
				runDown();
			}
		});
	}

	$effect(() => {
		if (mini.wall) return;
		document.addEventListener('pointermove', stir);
		document.addEventListener('pointerleave', settle);
		document.addEventListener('keydown', keyed);
		document.addEventListener('focusin', focusMoved);
		document.addEventListener('focusout', focusMoved);
		return () => {
			document.removeEventListener('pointermove', stir);
			document.removeEventListener('pointerleave', settle);
			document.removeEventListener('keydown', keyed);
			document.removeEventListener('focusin', focusMoved);
			document.removeEventListener('focusout', focusMoved);
			if (quietAt !== null) clearTimeout(quietAt);
			if (edgeAt !== null) clearTimeout(edgeAt);
		};
	});

	$effect(() => {
		if (mini.wall) return;
		stage.driven = true;
		return () => {
			stage.driven = false;
			stage.barHidden = false;
		};
	});

	$effect(() => {
		if (mini.wall || !stage.filling) return;
		stage.barHidden = !chromeUp;
	});

	$effect(() => {
		if (mini.wall) return;
		wallChrome.up = chromeUp;
		return () => {
			wallChrome.up = true;
		};
	});

	const chromeUp = $derived.by(() => {
		if (mini.wall) return mini.chromeUp;
		if (sentAway) return false;
		if (wall.waiting) return true;
		if (guide.tour === 'tour.theater') return true;
		if (overTheBar || focusHeld || screenBar.open !== null) return true;
		return stirred && atAnEdge;
	});

	const numbered = $derived(!mini.wall);

	let barRoom = $state(0);

	const BOTTOM = $derived(barRoom > 0 ? barRoom + STEP * 2 : EDGE_BAND);

	let boxWide = $state(0);
	let boxTall = $state(0);

	const GAP = feedGap();

	const roomForTheBar = $derived(boxWide === 0 || boxWide >= LEAST_FOR_THE_BAR);

	const band = $derived(roomForTheBar ? barRoom + STEP + GAP : 0);

	let barWide = $state(0);
	let footAt = $state<{ centre: number; below: number } | null>(null);

	function measureFoot() {
		footAt = frame === null || filled() ? null : footOf(frame);
	}

	$effect(() => {
		if (frame === null || mini.wall) return;
		measureFoot();
		const seen = new ResizeObserver(measureFoot);
		seen.observe(frame);
		window.addEventListener('resize', measureFoot);
		return () => {
			seen.disconnect();
			window.removeEventListener('resize', measureFoot);
			beside.foot = null;
		};
	});

	$effect(() => {
		if (mini.wall) return;
		const barTall = barRoom;
		const spare = boxWide - LEAST_FOR_THE_BAR;
		beside.foot = footAt && { ...footAt, barWide: roomForTheBar ? barWide : 0, barTall, spare };
	});

	const held = $derived(!mini.wall && roomForTheBar && chromeUp);

	let pictures = $state<HTMLElement | null>(null);
	let stood: DOMRect | null = null;
	let following = $state(false);
	let stopFollowing: (() => void) | null = null;
	let wasFilled = false;

	function filled(): boolean {
		return frame?.closest(':fullscreen') != null;
	}

	function cellsBox(): DOMRect | null {
		let box: DOMRect | null = null;
		for (const cell of pictures?.children ?? []) {
			const at = cell.getBoundingClientRect();
			if (at.width <= 0) continue;
			const left = Math.min(at.left, box?.left ?? at.left);
			const top = Math.min(at.top, box?.top ?? at.top);
			const right = Math.max(at.right, box?.right ?? at.right);
			const bottom = Math.max(at.bottom, box?.bottom ?? at.bottom);
			box = new DOMRect(left, top, right - left, bottom - top);
		}
		return box;
	}

	function measure() {
		if (!following && filled() === wasFilled) stood = cellsBox();
	}

	function place(from: DOMRect, k: number): boolean {
		if (frame === null || pictures === null) return false;
		frame.style.translate = frame.style.scale = frame.style.transformOrigin = '';
		boxWide = pictures.clientWidth;
		boxTall = pictures.clientHeight;
		flushSync();
		const to = cellsBox();
		if (to === null || k >= 1) return false;
		const wallAt = frame.getBoundingClientRect();
		const { x, y, sx, sy } = between(from, to, k);
		frame.style.transformOrigin = `${to.left - wallAt.left}px ${to.top - wallAt.top}px`;
		frame.style.translate = `${x}px ${y}px`;
		frame.style.scale = `${sx} ${sy}`;
		return true;
	}

	function stop() {
		stopFollowing?.();
		stopFollowing = null;
		following = false;
		if (frame) frame.style.translate = frame.style.scale = frame.style.transformOrigin = '';
	}

	function upFirst() {
		if (!mini.wall && filled() !== wasFilled) raise();
	}

	// quirk: A browser can draw a fullscreen change a frame before it fires fullscreenchange
	function changed() {
		if (mini.wall || frame === null || filled() === wasFilled) return;
		wasFilled = !wasFilled;
		follow(wasFilled);
	}

	function follow(entering: boolean) {
		const from = following ? cellsBox() : stood;
		stop();
		raise();
		if (from === null || motion.reduced) return measure();
		const pace = {
			duration: durationToken('--dur-slow', 320),
			curve: entering
				? easingToken('--ease', [0.2, 0, 0, 1])
				: easingToken('--ease-in', [0.4, 0, 1, 1])
		};
		following = true;
		stopFollowing = followEachFrame(from, pace, place, stop);
	}

	$effect(() => {
		void boxWide;
		void boxTall;
		measure();
	});

	$effect(() => {
		if (frame === null) return;
		wasFilled = filled();
		const resized = new ResizeObserver(changed);
		resized.observe(frame);
		document.addEventListener('pointerdown', measure, { capture: true, passive: true });
		document.addEventListener('keydown', measure, { capture: true, passive: true });
		window.addEventListener('fullscreenchange', upFirst, { capture: true });
		window.addEventListener('fullscreenchange', changed);
		return () => {
			resized.disconnect();
			window.removeEventListener('fullscreenchange', upFirst, { capture: true });
			document.removeEventListener('pointerdown', measure, { capture: true });
			document.removeEventListener('keydown', measure, { capture: true });
			window.removeEventListener('fullscreenchange', changed);
			stop();
		};
	});

	const settling = $derived(wall.opening && wall.cells.some((cell) => cell.shape === null));

	let placed = $state(false);

	$effect(() => {
		const measured = barRoom > 0 || !roomForTheBar;
		void pictures?.offsetHeight;
		placed = !settling && measured;
	});

	const tall = $derived(
		feedHeight(
			wall.shape,
			{ width: boxWide, height: boxTall },
			wall.cells.map((one) => one.shape),
			GAP
		)
	);

	let marksUp = $state(true);

	function openFilters(index: number) {
		wall.focus(index);
		screenBar.showByHover(FILTERS_PANEL);
	}

	function chooseFor(index: number) {
		wall.focus(index);
		screenBar.show(FILTERS_PANEL);
	}

	$effect(() => {
		wall.soundMovedAt;
		marksUp = true;
		const at = setTimeout(() => (marksUp = false), AUDIBLE_MARK_MS);
		return () => clearTimeout(at);
	});
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
	class="wall"
	class:following
	data-theater-wall
	bind:this={frame}
	style:--wall={grid}
	style:--feed-height={tall === null ? null : `${tall}px`}
	style:--band="{band}px"
	onpointerdowncapture={() => wall.unkey()}
>
	<div class="stages" use:screenChanges>
		<div
			class="grid"
			class:held
			class:settling
			class:unplaced={!placed}
			bind:this={pictures}
			bind:clientWidth={boxWide}
			bind:clientHeight={boxTall}
		>
			{#each wall.cells as cell, index (cell.key)}
				<CellView
					{wall}
					{cell}
					{index}
					{marksUp}
					{chromeUp}
					{numbered}
					echo={echoes[cell.key] ?? null}
					place={area(wall.shape.slots[index])}
					onpick={() => openFilters(index)}
					onchoose={() => chooseFor(index)}
					pointing={stirred}
					onfullscreen={onfullscreen ?? (() => {})}
				/>
			{/each}
		</div>

		{#if wall.waiting && !mini.wall}
			<TheaterStart {wall} />
		{/if}

		<StallBar
			{wall}
			up={roomForTheBar}
			quiet={!chromeUp}
			bind:tall={barRoom}
			bind:wide={barWide}
			aside={mini.wall ? 0 : beside.wide}
			asideAt={theaterAudioEnd() === 'left' ? 'start' : 'end'}
		/>
	</div>
</div>

<style>
	.wall {
		position: relative;
		flex: 1;
		min-block-size: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		background: var(--sift-bg);
	}

	.wall.following .grid {
		transition: none;
	}

	.stages {
		display: contents;
	}

	.grid {
		flex: 1;
		min-block-size: 0;
		display: grid;
		align-content: center;
		grid-template: var(--wall, '. .' 1fr / 1fr 1fr);
		justify-content: center;
		gap: var(--space-2);
		transition: margin-block-end var(--dur-slow) var(--ease-in);
	}

	.grid.settling {
		visibility: hidden;
	}

	.grid.held {
		margin-block-end: var(--band);
		transition: margin-block-end var(--dur-slow) var(--ease);
	}

	.grid.unplaced {
		transition: none;
	}

	.grid :global(.cell) {
		--stage-radius: var(--radius-sm);
		border-radius: var(--radius-sm);
		overflow: hidden;
	}
</style>
