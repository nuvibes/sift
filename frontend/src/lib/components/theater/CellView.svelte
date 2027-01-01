<script lang="ts">
	import { onDestroy, untrack } from 'svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import type { CellEcho } from '$lib/theater/echoes';
	import MediaStage from '$lib/components/player/MediaStage.svelte';
	import StageNotice from '$lib/components/player/StageNotice.svelte';
	import { noticeLabel, noticeWords } from '$lib/player/facts';
	import { seekTo } from '$lib/player/seek';
	import StatsPanel from '$lib/components/player/StatsPanel.svelte';
	import {
		attach,
		changeQuality,
		type Attachment,
		type PlaybackPlan,
		type Quality
	} from '$lib/player/playback';
	import { restFor } from '$lib/player/dwell.svelte';
	import { letGo, releaseVideo } from '$lib/player/let-go';
	import { thumbUrl } from '$lib/entity/art';
	import type { Cell } from '$lib/theater/cell.svelte';
	import type { CellPicture, CellSitting } from '$lib/theater/cell-parts';
	import { settle } from '$lib/theater/element';
	import { STALLED_WORDS, stallLimit, watchForStalls } from '$lib/theater/stall';
	import { ASSUMED } from '$lib/theater/fit';
	import { countView, type CellStart, type Wall } from '$lib/theater/wall.svelte';
	import { StartClock } from '$lib/theater/start-clock';
	import { FilledClock, SpeedTimes } from '$lib/player/inside';
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import { stage } from '$lib/components/shell/stage.svelte';
	import CellMenu from './CellMenu.svelte';
	import CellMarks from './CellMarks.svelte';
	import CellStill from './CellStill.svelte';
	import CellSays from './CellSays.svelte';

	interface Props {
		wall: Wall;
		cell: Cell;
		index: number;
		marksUp: boolean;
		chromeUp: boolean;
		numbered: boolean;
		echo?: CellEcho | null;
		onpick: () => void;
		onchoose?: () => void;
		pointing?: boolean;
		onfullscreen: () => void;
		place: string;
	}

	let {
		wall,
		cell,
		index,
		marksUp,
		chromeUp,
		numbered,
		echo = null,
		onpick,
		onchoose,
		pointing = true,
		onfullscreen,
		place
	}: Props = $props();

	let over = $state(false);
	const hovered = $derived(over && pointing);
	let told = $state<number | null>(null);

	let frame = $state<HTMLElement | null>(null);

	let video = $state<HTMLVideoElement | null>(null);
	let reached = 0;
	let picture = $state<ReturnType<typeof CellStill> | null>(null);
	const position = $derived(cell.position);
	const duration = $derived(cell.duration);
	let attachment: Attachment | null = null;
	let attached: string | null = null;
	let timer: ReturnType<typeof setTimeout> | null = null;

	const number = $derived(index + 1);
	const chromeGone = $derived(!chromeUp);
	const audible = $derived(wall.isAudible(index));

	let flashing = $state<number | null>(null);

	$effect(() => {
		const times = wall.chosenTimes;
		if (times === 0) return;
		told = times;
		if (!untrack(() => wall.everyCell || wall.focused === index)) return;
		flashing = times;
	});
	const marked = $derived(audible && marksUp);
	const still = $derived(cell.playing !== null && cell.playing.media_type !== 'video');

	const markWords = $derived.by(() => {
		if (still || cell.playing === null) return '';
		return noticeWords(cell.plan, cell.repair);
	});

	const markLabel = $derived(noticeLabel(cell.plan, cell.repair));
	const animation = $derived(cell.playing?.media_type === 'gif');

	const shape = $derived(`${cell.shape ?? ASSUMED}`);
	const seen = $derived(cell.measured?.file === cell.playing?.id ? cell.measured : null);

	const poster = $derived(
		cell.playing?.thumb ? thumbUrl({ id: cell.playing.id, art: cell.playing.art }) : undefined
	);

	$effect(() => {
		const file = cell.playing;
		const url = poster;
		if (!file || !url || still || (file.width && file.height)) return;
		const image = new Image();
		image.onload = () => cell.measurePoster(file.id, image.naturalWidth, image.naturalHeight);
		image.src = url;
		return () => (image.onload = null);
	});

	const holding = $derived(wall.paused || cell.paused || cell.state !== 'ready');
	const rests = $derived(
		animation
			? restFor('gif', cell.playing?.duration_ms ?? null, { pictures: false })
			: cell.timerSeconds
				? null
				: restFor('image', null, { pictures: true })
	);

	let recovered = false;
	const watch = watchForStalls(stalledOut, () => stallLimit(cell.plan));

	$effect(() => {
		const element = video;
		const plan = cell.plan;
		const file = cell.playing?.id ?? null;
		const id = file === null || plan === null ? file : `${file} ${plan.url}`;

		if (!element) {
			attachment?.detach();
			attachment = null;
			attached = null;
			if (still) cell.position = cell.duration = 0;
			return;
		}
		if (id === attached) return;

		attachment?.detach();
		attachment = null;
		attached = id;
		cell.position = 0;
		cell.duration = 0;
		watch.stop();
		recovered = false;

		if (id === null || plan === null) {
			release(element);
			return;
		}
		connect(element, plan);
	});

	function connect(element: HTMLVideoElement, plan: PlaybackPlan): void {
		const sized = cell.quality === null ? plan : { ...plan, url: cell.quality.url };
		attachment = attach(element, sized, brokeDown);
		settle(element, { muted: muted(), volume: cell.volume / 100, rate: cell.rate });
		if (!wall.paused) start(element);
	}

	function stalledOut() {
		const element = video;
		const plan = cell.plan;
		if (!element || plan === null || attached === null) return;
		if (element.paused || element.ended) return;
		if (!recovered) {
			recovered = true;
			attachment?.detach();
			if (reached > 0) cell.resumeAt = reached;
			connect(element, plan);
			void cell.reconnecting();
			watch.waiting();
			return;
		}
		void cell.failed(STALLED_WORDS);
	}

	$effect(() => {
		if (video) settle(video, { muted: muted(), volume: cell.volume / 100, rate: cell.rate });
	});

	$effect(() => {
		const element = video;
		if (!element || attached === null) return;
		if (wall.paused || cell.paused) {
			element.pause();
			watch.stop();
		} else start(element);
	});

	$effect(() => {
		const seconds = cell.timerSeconds;
		const showing = cell.playing?.id;
		const held = wall.paused || cell.paused;
		if (timer) clearTimeout(timer);
		timer = null;
		if (held || showing === undefined || seconds === null || seconds <= 0) return;
		timer = setTimeout(() => void cell.advance(), seconds * 1000);
	});

	onDestroy(() => {
		watch.stop();
		if (timer) clearTimeout(timer);
		if (cell.playing !== null && reached > 0) cell.resumeAt = reached;
		reportWatched();
		attachment?.detach();
		if (video) release(video);
	});

	function muted(): boolean {
		return wall.masterMuted || cell.muted;
	}

	const release = releaseVideo;

	function start(element: HTMLVideoElement): void {
		// quirk: One browser engine forgets a press across an await, and then refuses play()
		void element.play().catch(() => {});
	}

	function tick() {
		if (!video) return;
		if (video.currentTime !== reached) watch.moving();
		reached = video.currentTime;
		cell.position = video.currentTime;
		const id = cell.playing?.id;
		const back = id ? cell.loop.wrapAt(id, video.currentTime) : null;
		if (back !== null) video.currentTime = back;
	}

	let arriving = $state(false);

	function known() {
		if (!video) return;
		cell.duration = Number.isFinite(video.duration) ? video.duration : 0;
		if (cell.resumeAt !== null) {
			const at = Math.min(cell.resumeAt, cell.duration || cell.resumeAt);
			cell.resumeAt = null;
			// quirk: A browser paints a video's first frame before it honours a seek
			arriving = true;
			video.currentTime = at;
			cell.position = at;
		}
		const id = cell.playing?.id;
		if (id !== undefined) cell.measure(id, video.videoWidth, video.videoHeight);
	}

	function shown({ width, height }: { width: number; height: number }) {
		const id = cell.playing?.id;
		if (id === undefined) return;
		cell.measure(id, width, height);
		cell.started();
		onScreen(id);
	}

	let refusedPlan: PlaybackPlan | null = null;
	function brokeDown() {
		const plan = cell.plan;
		if (plan !== null && plan === refusedPlan) return;
		refusedPlan = plan;
		void cell.refused();
	}

	let watchingId: string | null = null;
	let sitting: CellSitting | null = null;
	let watchedMs = 0;
	let watchingFrom = 0;
	let speedTimes = new SpeedTimes();
	let filled = new FilledClock();
	let passes = 0;

	function playing() {
		watch.moving();
		const id = cell.playing?.id;
		cell.started();
		if (id === undefined) return;
		onScreen(id);
		const took = startClock.playing(id);
		if (took !== null && sitting !== null && sitting.started === null) sitting.started = took;
	}

	const startClock = new StartClock();
	let clocked: string | null = null;
	$effect(() => {
		const id = video && !still ? (cell.playing?.id ?? null) : null;
		if (id === clocked) return;
		clocked = id;
		if (id !== null) untrack(() => startClock.shown(id, wall.paused || cell.paused));
	});
	$effect(() => startClock.held(wall.paused || cell.paused));
	$effect(() => {
		const left = () => {
			if (document.visibilityState === 'hidden') startClock.hidden();
		};
		document.addEventListener('visibilitychange', left);
		return () => document.removeEventListener('visibilitychange', left);
	});

	function startOf(piece: CellSitting): CellStart {
		if (piece.started === null || piece.startSent) return {};
		piece.startSent = true;
		return { started_ms: piece.started, cell: number };
	}

	function onScreen(id: string) {
		if (id !== watchingId) {
			reportWatched();
			watchingId = id;
			watchedMs = 0;
			speedTimes = new SpeedTimes();
			filled = new FilledClock();
			filled.start();
			passes = 0;
			sitting = cell.sittingWith(id);
			wall.session?.shown(id);
		}
		if (!watchingFrom && !(wall.paused || cell.paused)) watchingFrom = performance.now();
	}

	function foldIn() {
		if (!watchingFrom) return;
		const spent = performance.now() - watchingFrom;
		watchedMs += spent;
		if (video) speedTimes.add(cell.rate, spent);
		watchingFrom = 0;
	}

	function reportWatched() {
		foldIn();
		const piece = sitting;
		const spent = Math.round(watchedMs);
		filled.stop();
		const inside = {
			speeds: speedTimes.read(),
			fullscreen_ms: filled.read(),
			completions: passes
		};
		watchingId = null;
		sitting = null;
		watchedMs = 0;
		if (piece === null || spent <= 0) return;
		void countView(piece, spent, wall.session?.id ?? null, inside, startOf(piece));
	}

	$effect(() => {
		if (wall.paused || cell.paused) foldIn();
		else if (watchingId !== null && !watchingFrom) watchingFrom = performance.now();
	});

	function ended() {
		watch.stop();
		if (watchingId !== null) passes += 1;
		void cell.ended();
	}

	function seek(seconds: number) {
		if (video) seekTo(video, seconds);
		cell.position = seconds;
	}

	$effect(() => {
		const seeks = video ? seek : null;
		cell.seek = seeks;
		cell.replay = replay;
		cell.shot = pictured;
		cell.changeQuality = resize;
		return () => {
			if (cell.seek === seeks) cell.seek = null;
			if (cell.replay === replay) cell.replay = null;
			if (cell.shot === pictured) cell.shot = null;
			if (cell.changeQuality === resize) cell.changeQuality = null;
		};
	});

	function resize(quality: Quality): void {
		const element = video;
		const plan = cell.plan;
		if (!element || plan === null || attachment === null) return;
		cell.quality = quality;
		attachment = changeQuality(element, attachment, plan, quality, brokeDown);
	}

	function pictured(): CellPicture {
		const still = video ? null : (picture?.image() ?? null);
		return { video, still, stage: frame };
	}

	function replay() {
		if (!video) return;
		const id = cell.playing?.id;
		const from = id ? cell.loop.startFor(id) : 0;
		video.currentTime = from;
		cell.position = from;
		start(video);
	}

	function pressed() {
		wall.focus(index);
	}

	function pressedTwice() {
		wall.focus(index);
		onfullscreen();
	}
</script>

{#snippet cellNotice()}
	<StageNotice label={markLabel}>{markWords}</StageNotice>
{/snippet}

<!-- DRESSED BY: .chosen (CellMarks draws the chosen look from its own `chosen` prop; the class names the cell's state) -->
<section
	class="cell"
	class:audible={marked}
	class:chosen={wall.focused === index}
	style:grid-area={place}
	style:--shape={shape}
	aria-label="Cell {number}"
	bind:this={frame}
	onpointerenter={() => (over = true)}
	onpointerleave={() => (over = false)}
>
	<ContextMenu
		items={cellMenu}
		label="Cell {number}"
		triggerClass="cell-trigger"
		portalTo={stage.whatFillsTheWindow}
		holdOpens
	>
		<MediaStage notice={markWords ? cellNotice : undefined}>
			{#snippet media()}
				{#if cell.playing && !still}
					<!-- svelte-ignore a11y_media_has_caption -->
					<video
						bind:this={video}
						{@attach letGo}
						class="picture"
						class:arriving
						{poster}
						muted
						preload="none"
						playsinline
						ontimeupdate={tick}
						onloadedmetadata={known}
						onseeked={() => (arriving = false)}
						onplaying={playing}
						onwaiting={watch.waiting}
						onstalled={watch.waiting}
						onended={ended}
						onerror={brokeDown}
						onclick={pressed}
						ondblclick={pressedTwice}
					></video>
				{:else if cell.playing && cell.plan}
					<Pressable
						class="still"
						feedback="none"
						radius="md"
						aria-label="Cell {number}"
						onclick={pressed}
						ondblclick={pressedTwice}
					>
						<CellStill
							bind:this={picture}
							id={cell.playing.id}
							mediaType={cell.playing.media_type}
							held={holding}
							rest={rests}
							onshown={shown}
							onrested={() => cell.ended()}
							onfailed={brokeDown}
						/>
					</Pressable>
				{/if}

				<CellSays
					{wall}
					{cell}
					{number}
					onchoose={onchoose ?? onpick}
					onpress={pressed}
					onpressTwice={pressedTwice}
				/>

				<CellMarks
					{number}
					{numbered}
					quiet={chromeGone}
					{marked}
					chosen={wall.focused === index && !wall.waiting}
					aimed={wall.aimedAt(index)}
					{hovered}
					{told}
					{flashing}
					onflashed={() => (flashing = null)}
					waits={cell.narrowingWaits}
					{echo}
				/>

				{#if cell.factsOpen}
					<StatsPanel
						file={cell.facts}
						plan={cell.plan}
						{position}
						{duration}
						media={video}
						playingWide={seen?.width ?? 0}
						playingTall={seen?.height ?? 0}
						source={cell.source.trim() || 'Everything'}
						state={cell.state}
						{still}
						kind={still ? (animation ? 'GIF' : 'Photo') : null}
						label="Stats for nerds, cell {number}"
					/>
				{/if}
			{/snippet}
		</MediaStage>
	</ContextMenu>
</section>

{#snippet cellMenu()}
	<CellMenu {wall} {cell} {index} {onpick} {onfullscreen} ontimer={() => (cell.timing = true)} />
{/snippet}

<style>
	.cell {
		position: relative;
		min-inline-size: 0;
		min-block-size: 0;
		aspect-ratio: var(--shape, auto);
		block-size: var(--feed-height, 100%);
		inline-size: auto;
		align-self: center;
		justify-self: center;
		--stage-height: 100%;
		--stage-radius: 0;
		animation: rise var(--dur-base) var(--ease);
	}

	:global(.cell-trigger) {
		block-size: 100%;
		inline-size: 100%;
	}

	.picture.arriving {
		visibility: hidden;
	}

	.cell .picture {
		cursor: pointer;
	}

	.cell :global(.still) {
		inline-size: 100%;
		block-size: 100%;
	}

	:global(:root[data-motion='reduce']) .cell {
		animation-name: appear;
	}

	.cell::after {
		content: '';
		position: absolute;
		inset: 0;
		z-index: 4;
		border: 2px solid var(--sift-accent);
		opacity: 0;
		transition: opacity var(--dur-base) var(--ease);
		pointer-events: none;
	}

	.cell.audible::after {
		opacity: 1;
	}

	.cell :global(.say-press) {
		position: absolute;
		inset: 0;
		z-index: 1;
		display: grid;
		place-items: center;
		padding: var(--space-5);
		background: var(--sift-scrim-strong);
	}
</style>
