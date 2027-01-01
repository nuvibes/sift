<script lang="ts">
	/* LIVE: nothing moves it (one random file asked for on a press and opened immediately; nothing is kept) */
	import { onDestroy, onMount, untrack } from 'svelte';
	import { handover } from '$lib/player/mini.svelte';
	import FullscreenButton from './FullscreenButton.svelte';
	import RunControls from './RunControls.svelte';
	import ScreenshotButton from './ScreenshotButton.svelte';
	import PlayerBar from './PlayerBar.svelte';
	import Separator from '$lib/components/common/Separator.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import KeyEcho from '$lib/components/common/KeyEcho.svelte';
	import { Zoomable } from '$lib/components/common/zoom.svelte';
	import FileUnreachable from './FileUnreachable.svelte';
	import { whileOutOfReach } from '$lib/player/out-of-reach.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { RANDOM_OPENS } from '$lib/tips/hints';
	import { getStage } from './stage.svelte';
	import { dwell, restFor } from '$lib/player/dwell.svelte';
	import {
		loopModeIcon,
		loopModeLabel,
		loopRepeats,
		nextLoopMode,
		PICTURES_LEFT_OUT,
		PLAYS_THROUGH_ONLY
	} from '$lib/player/loop-modes';
	import { run } from '$lib/player/run.svelte';
	import { toggleShuffle } from '$lib/player/asset-view';
	import { api, fetchInSession } from '$lib/api/client';
	import StatsPanel from './StatsPanel.svelte';
	import { TAP_AGAIN_MS, Taps } from './taps';
	import { type FileFacts } from '$lib/player/facts';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { mini } from '$lib/player/mini.svelte';
	import { handOffSitting, noteMagnified } from '$lib/player/sitting.svelte';
	import { pressed, type Actions, type PlayerAction } from '$lib/shell/shortcuts';
	import type { Offerable } from '$lib/remote/offer.svelte';
	import { loudness } from '$lib/player/loudness.svelte';
	import { canDriveAnimations, driveAnimation, type Animation } from '$lib/player/animation';
	import type { components } from '$lib/api/schema';
	import { ACTS, keyOf } from '$lib/player/acts';
	import { drawsHeic, drawsHeicNow } from './heic';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';

	interface Props {
		id: string;
		mediaType?: string;
		durationMs?: number | null;
		onplayedthrough?: () => void;
		reachedByRun?: boolean;
		onopen?: (id: string, runs: boolean) => void;
		onpicturesize?: (size: { width: number; height: number }) => void;
		compact?: boolean;
		onprevious?: () => void;
		onnext?: () => void;
		held?: boolean;
		file?: FileFacts | null;
		mayNotDraw?: boolean;
	}

	let {
		id,
		mediaType = 'image',
		durationMs = null,
		compact = false,
		onprevious,
		onnext,
		onplayedthrough,
		reachedByRun = false,
		onopen,
		onpicturesize,
		held = false,
		file = null,
		mayNotDraw = false
	}: Props = $props();

	onMount(() => void dwell.load());

	const restLength = $derived(
		onplayedthrough && dwell.known && run.movesOnAfter(dwell.mode)
			? restFor(mediaType, durationMs, { pictures: dwell.pictures })
			: null
	);
	let begun = $state(false);
	const rest = $derived(restLength !== null && (reachedByRun || begun) ? restLength : null);
	const waits = $derived(restLength !== null && rest === null);
	$effect(() => {
		void id;
		if (rest === null || stopped) return;
		const timer = setTimeout(() => onplayedthrough?.(), rest);
		return () => clearTimeout(timer);
	});

	const frame = getStage();

	const view = new Zoomable();
	$effect(() => {
		if (view.magnified) untrack(() => noteMagnified(id));
	});

	let img = $state<HTMLImageElement | null>(null);

	const driven = $derived(mediaType === 'gif' && canDriveAnimations());
	const playWhy = $derived(
		!onplayedthrough || driven || rest !== null || waits
			? undefined
			: run.movesOnAfter(dwell.mode)
				? PICTURES_LEFT_OUT
				: PLAYS_THROUGH_ONLY
	);
	let frozen = $state<HTMLCanvasElement | null>(null);
	let running: Animation | null = null;
	let ending: AbortController | null = null;
	let animating: string | null = null;
	let paused = $state(false);
	const stopped = $derived(held || paused);
	let repeatPresses = $state(0);
	let shufflePresses = $state(0);
	$effect(() => {
		void id;
		paused = false;
		begun = false;
	});
	$effect(() => {
		const canvas = frozen;
		const wanted = driven ? id : null;
		if (wanted === animating) return;
		ending?.abort();
		running = null;
		animating = wanted;
		if (wanted === null || canvas === null) return;
		const heldAtStart = held;
		const ended = new AbortController();
		ending = ended;
		void driveAnimation(`/api/assets/${wanted}/stream`, canvas, {
			held: stopped,
			signal: ended.signal,
			onsize: (size) => onpicturesize?.(size),
			onfail: () => void lost()
		}).then((made) => {
			if (made === null || ended.signal.aborted) return;
			running = made;
			if (held !== heldAtStart) (stopped ? made.pause : made.play)();
		});
	});
	$effect(() => {
		if (stopped) running?.pause();
		else running?.play();
	});
	onDestroy(() => {
		ending?.abort();
		running = null;
	});
	function toggleHeld(): void {
		paused = !paused;
	}

	function pressPlay(): void {
		if (waits) {
			begun = true;
			paused = false;
		} else toggleHeld();
	}
	const looksPlaying = $derived(!waits && (driven || rest !== null) && !stopped);

	const copies = $derived(held && mediaType === 'gif' && !driven);
	let loads = $state(0);
	let copyOf = $state<HTMLCanvasElement | null>(null);
	let copied = $state(false);
	$effect(() => {
		void loads;
		copied = false;
		if (!copies || !copyOf || !img?.naturalWidth) return;
		copyOf.width = img.naturalWidth;
		copyOf.height = img.naturalHeight;
		copyOf.getContext('2d')?.drawImage(img, 0, 0);
		copied = true;
	});

	$effect(() => {
		view.watch(driven ? frozen : img);
	});

	let unreachable = $state(false);
	let copy = $state(false);
	let undrawable = $state(false);
	let heic = $state(drawsHeicNow());
	$effect(() => {
		if (mayNotDraw && heic === undefined) void drawsHeic().then((answer) => (heic = answer));
	});
	const fromCopy = $derived(copy || (mayNotDraw && heic === false));
	const holding = $derived(mayNotDraw && heic === undefined && !copy);
	$effect(() => {
		void id;
		unreachable = gone = false;
		copy = false;
		undrawable = false;
	});

	async function isThere(asked: string): Promise<boolean> {
		try {
			return (await fetchInSession(`/api/assets/${asked}/stream`, { method: 'HEAD' })).ok;
		} catch {
			return false;
		}
	}

	let gone = false;

	async function lost(): Promise<void> {
		unreachable = true;
		const asked = id;
		const there = await isThere(asked);
		if (asked === id) gone = !there;
	}

	whileOutOfReach(
		() => unreachable,
		() => {
			const asked = id;
			void isThere(asked).then((there) => {
				if (asked !== id || !unreachable) return;
				if (there && gone) unreachable = false;
				gone = !there;
			});
		}
	);

	async function drawFailed(): Promise<void> {
		if (copy) {
			undrawable = true;
			return;
		}
		if (mayNotDraw && !fromCopy) {
			copy = true;
			return;
		}
		const asked = id;
		const there = await isThere(asked);
		if (asked !== id) return;
		if (fromCopy) {
			if (there) undrawable = true;
			else unreachable = gone = true;
			return;
		}
		if (there) copy = true;
		else unreachable = gone = true;
	}

	$effect(() => {
		void id;
		void frame?.isFullscreen;
		view.reset();
	});

	$effect(() => {
		view.canMagnify = frame?.isFullscreen === true;
	});

	const taps = new Taps();
	let byFinger = false;

	export function isMagnified(): boolean {
		return view.magnified;
	}

	function fingerOf(event: PointerEvent): boolean {
		return phoneWidth.yes && !compact && event.pointerType === 'touch';
	}

	function onWheel(event: WheelEvent): void {
		if (!frame?.isFullscreen) return;
		if (view.wheel(event)) frame.wake();
	}

	function onPointerDown(event: PointerEvent): void {
		byFinger = fingerOf(event);
		if (byFinger) return view.touch(event);
		if (!frame?.isFullscreen) return;
		view.grab(event);
	}

	function onPointerMove(event: PointerEvent): void {
		if (fingerOf(event)) return view.touchMove(event);
		view.drag(event);
	}

	function onPointerUp(event: PointerEvent): void {
		if (fingerOf(event)) return view.touchEnd(event);
		view.release(event);
	}

	const A_SECOND_CLICK_MAY_STILL_COME = 260;

	let waiting: ReturnType<typeof setTimeout> | null = null;
	let stepped = false;

	function forgetTheHeldPress(): void {
		if (waiting !== null) clearTimeout(waiting);
		waiting = null;
	}

	function onPress(event: MouseEvent): void {
		if (byFinger) {
			forgetTheHeldPress();
			if (taps.count(event) % 2 === 0) view.doubleTap(event);
			else waiting = setTimeout(() => frame?.aside(), TAP_AGAIN_MS);
			return;
		}
		if (event.detail > 1) return;
		stepped = false;
		forgetTheHeldPress();
		if (!frame?.isFullscreen || view.panned) return;
		const at = { clientX: event.clientX, clientY: event.clientY };
		waiting = setTimeout(() => {
			waiting = null;
			stepped = view.step(at);
			if (stepped) frame?.wake();
		}, A_SECOND_CLICK_MAY_STILL_COME);
	}

	function onDoubleClick(): void {
		if (byFinger) return;
		forgetTheHeldPress();
		if (stepped) view.undoStep();
		stepped = false;
		frame?.toggleFullscreen();
	}

	$effect(() => {
		if (compact || !frame?.element) return;
		untrack(() => {
			if (handover.takeFill(id) && !document.fullscreenElement) frame.toggleFullscreen();
		});
	});
	onDestroy(forgetTheHeldPress);

	function backAround(): void {
		if (frame?.alone) frame.wake();
	}
	$effect(() => {
		if (undrawable || unreachable) untrack(backAround);
	});
	onDestroy(backAround);

	function holdControl(event?: PointerEvent) {
		frame?.hold(event);
	}

	function releaseControl() {
		frame?.wake();
	}

	let statsOpen = $state(false);
	let finding = $state(false);

	async function randomize() {
		if (finding) return;
		finding = true;
		try {
			const answer = await api.get<components['schemas']['AssetSummary']>('/assets/random', {
				query: { avoiding: id }
			});
			if (answer?.id)
				onopen?.(answer.id, answer.media_type === 'video' || answer.media_type === 'gif');
			else toasts.show('There are no other files to show');
		} catch {
			toasts.show('There are no other files to show');
		} finally {
			finding = false;
		}
	}

	function toMini() {
		mini.open(
			{ id, mediaType, sitting: handOffSitting(id, 'panel') },
			{ width: window.innerWidth, height: window.innerHeight },
			{
				handover: true
			}
		);
	}

	export function pictureSize(): { width: number; height: number } | null {
		if (driven) {
			if (!frozen || !frozen.width || !frozen.height) return null;
			return { width: frozen.width, height: frozen.height };
		}
		if (!img || !img.naturalWidth || !img.naturalHeight) return null;
		return { width: img.naturalWidth, height: img.naturalHeight };
	}

	const actions: Actions<PlayerAction> = {
		'player.playPause': ({ value }) => {
			if (!driven && rest === null && !waits) return false;
			const wantsPlaying = value === null ? !looksPlaying : value === 1;
			if (wantsPlaying !== looksPlaying) pressPlay();
			return true;
		},
		'player.fill': () => {
			if (!frame) return false;
			frame.toggleFullscreen();
			return true;
		},
		'player.corner': () => {
			toMini();
			return true;
		},
		'player.repeat': ({ key, value }) => {
			if (key === null && value !== null) return dwell.chooseAt(value);
			void dwell.choose(nextLoopMode(dwell.mode));
			repeatPresses += 1;
			return true;
		},
		'player.shuffle': ({ key, value }) => {
			if (key === null && value !== null && run.shuffle === (value === 1)) return true;
			toggleShuffle(id);
			if (key !== null) shufflePresses += 1;
			return true;
		}
	};

	export function remote(): Offerable {
		const table: Actions<PlayerAction> = { ...actions };
		if (!driven && rest === null && !waits) delete table['player.playPause'];
		if (onprevious)
			table['player.previous'] = ({ key }) => {
				if (key !== null || !onprevious) return false;
				onprevious();
				return true;
			};
		if (onnext)
			table['player.next'] = ({ key }) => {
				if (key !== null || !onnext) return false;
				onnext();
				return true;
			};
		return {
			actions: table,
			state: () => ({
				playing: looksPlaying,
				position: 0,
				length: mediaType === 'gif' && durationMs ? durationMs / 1000 : null,
				file: id,
				volume: loudness.level,
				muted: true,
				repeat: dwell.mode,
				shuffle: run.shuffle
			})
		};
	}

	function onKeydown(event: KeyboardEvent) {
		if (compact) return;
		if (event.target instanceof HTMLElement && event.target.closest('input, textarea')) return;
		pressed(event, actions);
	}

	onMount(() => {
		window.addEventListener('keydown', onKeydown);
		return () => window.removeEventListener('keydown', onKeydown);
	});
</script>

<!--
	svelte-ignore a11y_no_noninteractive_element_interactions: the double-click is an addition to
	the button below rather than the only way to reach fullscreen, which is what makes it a shortcut
	and not the sole affordance. Same gesture the video takes, on purpose.
-->
{#if undrawable}
	<div class="gone">
		<Empty scope="page" icon="hide_image" title="Your browser doesn't support this picture format">
			Click Save to device to download the original, then open it in an app that supports it.
		</Empty>
	</div>
{:else if unreachable}
	<div class="gone">
		<FileUnreachable {id} {compact} />
	</div>
{:else}
	<!-- svelte-ignore a11y_click_events_have_key_events: magnifying is a POINTER affordance and has
	     no keyboard meaning: a press steps the zoom about the point pressed, and there is no point
	     without a pointer. Nothing is reachable only this way, and the wheel and the drag beside it
	     are exempt for the same reason. -->
	{#if driven}
		<canvas
			bind:this={frozen}
			class="picture"
			aria-label="GIF"
			style:cursor={view.cursor}
			style:scale={view.scale}
			style:translate={view.offset}
			style:transition={view.transition}
			onclick={onPress}
			ondblclick={onDoubleClick}
			onwheel={onWheel}
			onpointerdown={onPointerDown}
			onpointermove={onPointerMove}
			onpointerup={onPointerUp}
			onpointercancel={onPointerUp}
		></canvas>
	{:else}
		<img
			bind:this={img}
			class:hidden={copied}
			src={holding
				? undefined
				: fromCopy
					? `/api/assets/${id}/rendition`
					: `/api/assets/${id}/stream`}
			onload={() => {
				loads += 1;
				const size = pictureSize();
				if (size) onpicturesize?.(size);
			}}
			onerror={() => void drawFailed()}
			alt=""
			style:cursor={view.cursor}
			style:scale={view.scale}
			style:translate={view.offset}
			style:transition={view.transition}
			onclick={onPress}
			ondblclick={onDoubleClick}
			onwheel={onWheel}
			onpointerdown={onPointerDown}
			onpointermove={onPointerMove}
			onpointerup={onPointerUp}
			onpointercancel={onPointerUp}
		/>
		{#if copies}
			<canvas class="picture" class:hidden={!copied} bind:this={copyOf}></canvas>
		{/if}
	{/if}
{/if}

{#if !compact}
	<div class="key-echoes">
		{#key id}
			<KeyEcho
				icon={loopModeIcon(dwell.mode)}
				label={loopModeLabel(dwell.mode)}
				muted={!loopRepeats(dwell.mode)}
				press={repeatPresses}
			/>
			<KeyEcho
				icon="shuffle"
				label={run.shuffle ? ACTS.shuffle : 'In order'}
				muted={!run.shuffle}
				press={shufflePresses}
			/>
		{/key}
	</div>
{/if}
{#if !compact}
	<PlayerBar
		position={0}
		duration={0}
		onseek={() => {}}
		seekable={false}
		oneRow={phoneWidth.yes && !driven}
		sound={false}
		playing={looksPlaying}
		playable={driven || rest !== null || waits}
		{playWhy}
		timed={false}
		onplay={pressPlay}
		onback={onprevious}
		onforward={onnext}
		backLabel={ACTS.previous}
		forwardLabel={ACTS.next}
		keyboard="picture"
		muted={true}
		volume={0}
		onmute={() => {}}
		onvolume={() => {}}
		tray={pictureTray}
		trayLabel="This picture"
		trailing={pictureTrailing}
		onhold={holdControl}
		onrelease={releaseControl}
	/>
{/if}

{#snippet pictureTray()}
	<Hint heading={ACTS.clip} sentence="You can't clip a picture." placement="top">
		<Button tone="ghost" icon="content_cut" aria-label="You can't clip a picture" disabled />
	</Hint>
	<ScreenshotButton
		of={id}
		still={driven ? frozen : img}
		stage={frame?.element ?? null}
		portalTo={frame?.isFullscreen ? frame.element : null}
	/>
	<Hint heading={ACTS.quality} sentence="A picture only has one quality." placement="top">
		<Button tone="ghost" icon="video_settings" aria-label="A picture has one size" disabled />
	</Hint>
	<Hint
		heading={ACTS.randomize}
		sentence={onopen ? RANDOM_OPENS : "You can't open a random file from here."}
		placement="top"
	>
		<Button
			tone="ghost"
			icon="casino"
			aria-label={onopen ? ACTS.randomize : "You can't open a random file from here"}
			disabled={!onopen}
			onclick={randomize}
		/>
	</Hint>
	<RunControls
		repeat={{ mode: dwell.mode, onpress: () => void dwell.choose(nextLoopMode(dwell.mode)) }}
		shuffle={{ on: run.shuffle, onpress: () => toggleShuffle(id) }}
		keyboard="picture"
	/>
	<Hint heading="Set the loop start" sentence="You can't loop a picture." placement="top">
		<Button tone="ghost" icon="all_inclusive" aria-label="You can't loop a picture" disabled />
	</Hint>
	<Hint heading={ACTS.saveLoop} sentence="You can't loop a picture." placement="top">
		<Button tone="ghost" icon="bookmark_add" aria-label="A picture has no loop to save" disabled />
	</Hint>
	<Tooltip label={ACTS.stats} placement="top">
		<Button
			tone="ghost"
			icon="cognition_2"
			aria-label={ACTS.stats}
			pressed={statsOpen}
			onclick={() => (statsOpen = !statsOpen)}
		/>
	</Tooltip>
{/snippet}

{#snippet pictureTrailing()}
	<Separator vertical />
	<Hint heading={ACTS.audioPlayer} sentence="A picture doesn't have sound.">
		<Button tone="ghost" icon="cadence" aria-label="A picture doesn't have sound" disabled />
	</Hint>
	<Tooltip label={ACTS.miniPlayer} shortcut={keyOf('miniPlayer', 'picture')}>
		<Button tone="ghost" icon="picture_in_picture" aria-label={ACTS.miniPlayer} onclick={toMini} />
	</Tooltip>
	<FullscreenButton keyboard="picture" />
{/snippet}

{#if statsOpen && !compact}
	<StatsPanel {file} still kind={mediaType === 'gif' ? 'GIF' : 'Photo'} position={0} duration={0} />
{/if}

<style>
	.key-echoes {
		position: absolute;
		inset-block-start: var(--space-5);
		inset-inline-start: var(--space-5);
		z-index: 2;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		pointer-events: none;
	}

	.gone {
		display: grid;
		align-content: center;
		place-items: center;
		block-size: 100%;
		min-block-size: 16rem;
		padding: var(--space-6);
	}

	img,
	.picture {
		display: block;
		cursor: pointer;
	}

	.hidden {
		display: none;
	}
</style>
