<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Separator from '$lib/components/common/Separator.svelte';
	import { onMount, untrack } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import { saveSettings } from '$lib/settings-ui/settings';
	import { arrivals, settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { whileOutOfReach } from '$lib/player/out-of-reach.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { run } from '$lib/player/run.svelte';
	import { letGo } from '$lib/player/let-go';
	import { abLoop } from '$lib/player/loop.svelte';
	import { clipTheStretch } from '$lib/edit/edit.svelte';
	import { keepTheLast } from '$lib/player/snapshot';
	import { nextLoopMode, type LoopMode } from '$lib/player/loop-modes';
	import { ACTS, keyOf } from '$lib/player/acts';
	import { muteEcho, skipEcho, type Echo } from '$lib/theater/echoes';
	import { taken } from '$lib/player/keys';
	import { dropWaitingSeek, seekTo as seekVideoTo } from '$lib/player/seek';
	import { dwell } from '$lib/player/dwell.svelte';
	import {
		afterTheFrame,
		attach,
		changeQuality,
		MUTED_KEY,
		planFor,
		planForWithout,
		readPlaybackPreferences,
		requestPlay,
		startAt,
		type Attachment,
		type PlaybackPlan,
		type Quality
	} from '$lib/player/playback';
	import FullscreenButton from './FullscreenButton.svelte';
	import { keepPlayingAcrossExit } from './fullscreen';
	import { handPlace } from './motion';
	import StatsPanel from './StatsPanel.svelte';
	import PlayerBar from './PlayerBar.svelte';
	import PlayerDrawer from './PlayerDrawer.svelte';
	import PlayerState from './PlayerState.svelte';
	import PlayerEchoes from './PlayerEchoes.svelte';
	import { PicturePress } from './picture-press.svelte';
	import { PlayerKeys } from './player-keys';
	import { WatchReport } from './watch-report';
	import { getStage } from './stage.svelte';
	import { usable, type SpriteSheet } from '$lib/player/trickplay';
	import type { FileFacts } from '$lib/player/facts';
	import { handover, mini } from '$lib/player/mini.svelte';
	import { beforeNavigate } from '$app/navigation';
	import { page } from '$app/state';
	import { takeDismissal, takePlan, toggleShuffle } from '$lib/player/asset-view';
	import { popoutLeavesToMini } from '$lib/shell/interface-state.svelte';
	import { watching as playback } from '$lib/player/watching.svelte';
	import type { SittingPlace } from '$lib/player/sitting.svelte';
	import { loudness } from '$lib/player/loudness.svelte';
	import { spriteUrl } from '$lib/entity/art';
	import { pressed } from '$lib/shell/shortcuts';
	import type { Offerable } from '$lib/remote/offer.svelte';
	import type { components } from '$lib/api/schema';

	interface Props {
		id: string;
		draggable?: boolean;
		poster?: string;
		sprite?: SpriteSheet | null;
		art?: string | null;
		compact?: boolean;
		onprevious?: () => void;
		onnext?: () => void;
		onprogress?: (seconds: number) => void;
		onplan?: (plan: PlaybackPlan | null) => void;
		favorite?: boolean;
		rating?: number | null;
		onopen?: (id: string, runs: boolean) => void;
		file?: FileFacts | null;
		onplayedthrough?: () => void;
		seekTo?: { ms: number } | null;
		onplaystate?: (playing: boolean) => void;
		onstarted?: () => void;
		onnoframe?: (without: boolean) => void;
		ondurationknown?: (seconds: number) => void;
		startPaused?: boolean;
		place?: SittingPlace;
	}

	let {
		id,
		draggable = false,
		poster,
		sprite = null,
		art = null,
		compact = false,
		onprevious,
		onnext,
		onprogress,
		onplan,
		onplaystate,
		onstarted,
		onnoframe,
		ondurationknown,
		favorite = false,
		rating = null,
		onopen,
		file = null,
		onplayedthrough,
		seekTo = null,
		startPaused = false,
		place
	}: Props = $props();

	let video = $state<HTMLVideoElement | null>(null);
	const frame = getStage();

	let plan = $state<PlaybackPlan | null>(null);
	let failed = $state(false);
	let scanQueued = $state(false);
	let overridden = $state(false);
	let problem = $state<string | null>(null);
	let unasked = $state(false);
	let replanned = $state(false);
	const loop = $derived(dwell.mode);
	let playing = $state(false);
	let muted = $state(false);
	let position = $state(0);
	let duration = $state(0);

	let attachment: Attachment | null = null;

	let chosen = $state<Quality | null>(null);
	let qualityOpen = $state(false);
	let keepOpen = $state(false);

	let repeatPresses = $state(0);
	let shufflePresses = $state(0);
	let loopPresses = $state(0);
	let keyed = $state<Echo>(muteEcho(false));
	let keyedPresses = $state(0);

	function echo(what: Echo): void {
		keyed = what;
		keyedPresses += 1;
	}
	// svelte-ignore state_referenced_locally: the INITIAL id is exactly what is wanted here. What
	let watching = $state(id);

	$effect(() => {
		if (compact || !frame?.element) return;
		untrack(() => {
			if (handover.takeFill(watching) && !document.fullscreenElement) frame.toggleFullscreen();
		});
	});
	// svelte-ignore state_referenced_locally: the place at the moment the FIRST sitting begins.
	let sittingPlace = place;

	const HEAT_BUCKETS = 100;

	const watch = new WatchReport(
		{
			position: () => position,
			duration: () => duration,
			rate: () => video?.playbackRate ?? 1,
			playhead: () => (video ? video.currentTime : null),
			viewAt: () => plan?.view_at_ms ?? 0,
			post: (piece, final, after) => {
				const to = `/assets/${watching}/view` as const;
				const sent = { body: { ...sittingPlace, ...piece }, keepalive: final };
				return after ? after.then(() => api.post(to, sent)) : api.post(to, sent);
			}
		},
		HEAT_BUCKETS
	);
	let resumed = false;
	let started = false;

	const ready = $derived(
		plan !== null && plan.route !== 'unread' && (plan.streamable || overridden)
	);

	// quirk: A browser refuses play() outside a press on a new element but not on one already pressed
	let heldAcross = $state(false);
	const drawn = $derived(ready || heldAcross);

	let replays = $state<readonly number[] | null>(null);

	async function loadReplays(clip: string) {
		replays = null;
		try {
			const curve = await api.get<components['schemas']['ReplayCurve']>(`/assets/${clip}/replays`);
			if (clip === watching) replays = curve.worth_drawing ? curve.heat : null;
		} catch {}
	}

	$effect(() => {
		const next = id;
		untrack(() => {
			if (next === watching) return;
			void watch.report(true);
			teardown();
			abLoop.unwatch(watching);
			abLoop.watch(next);
			watching = next;
			sittingPlace = place;
			watch.restart();
			resumed = false;
			started = false;
			position = 0;
			duration = 0;
			problem = null;
			failed = away = false;
			scanQueued = false;
			overridden = false;
			heldAcross = video !== null;
			plan = null;
			onplan?.(null);
			replays = null;
			void load();
		});
	});

	whenChanged(settingChanges, () => void readPreferences());

	whenChanged(arrivals, () => {
		if (plan?.route === 'unread' || (failed && scanQueued)) void load();
	});

	let away = $state(false);
	whileOutOfReach(
		() => away,
		() => void load()
	);

	onMount(() => {
		abLoop.watch(watching);
		watch.start();
		void load();
		const onLeave = () => (watch.release(), void watch.report());
		window.addEventListener('pagehide', onLeave);
		return () => {
			window.removeEventListener('pagehide', onLeave);
			loudness.settle();
			teardown();
			// quirk: A video element torn down while it plays fires no pause
			if (playing) playback.stopped();
			watch.stop();
			watch.release();
			void watch.report();
			abLoop.unwatch(watching);
		};
	});

	async function load() {
		const wanted = watching;
		unasked = false;
		replanned = false;
		try {
			const answer = await (takePlan(wanted) ?? planFor(wanted));
			if (wanted !== watching) return;
			if (cannotRead(answer)) return;
			failed = away = false;
			plan = answer;
			heldAcross = false;
			onplan?.(answer);
			chosen = null;
			qualityOpen = false;
			await readPreferences();
		} catch (error) {
			if (wanted !== watching) return;
			heldAcross = false;
			if (error instanceof ApiError && error.status === 404) failed = true;
			else unasked = true;
		}
	}

	// quirk: canPlayType guesses from a string, so a browser can fail on a file it said it plays
	async function replanWithout(message: string) {
		const wanted = watching;
		replanned = true;
		try {
			const answer = await planForWithout(wanted, file?.vcodec);
			if (wanted !== watching) return;
			if (cannotRead(answer)) return;
			if (answer.route === 'direct') {
				problem = message;
				return;
			}
			problem = null;
			plan = answer;
			onplan?.(answer);
		} catch {
			if (wanted === watching) problem = message;
		}
	}

	function cannotRead(answer: PlaybackPlan): boolean {
		if (!answer.unreadable) return false;
		teardown();
		if (plan !== null) onplan?.(null);
		[plan, failed, away, heldAcross, scanQueued] = [null, true, true, false, answer.scan_queued];
		return true;
	}

	async function readPreferences(): Promise<void> {
		const off = await readPlaybackPreferences();
		if (off !== null) muted = off;
	}

	$effect(() => {
		const element = video;
		const level = loudness.level;
		if (element) element.volume = level / 100;
	});

	$effect(() => {
		const element = video;
		if (!element) return;
		return keepPlayingAcrossExit(element, () => requestPlay(element));
	});

	$effect(() => {
		const element = video;
		const off = muted;
		if (element) element.muted = off;
	});

	function setLoop(mode: LoopMode) {
		void dwell.choose(mode);
	}

	$effect(() => {
		const element = video;
		const current = plan;
		if (!element || !current || !ready) return;

		attachment = attach(element, current, (message) => {
			if (current.route === 'direct' && !replanned) void replanWithout(message);
			else problem = message;
		});
		return () => {
			attachment?.detach();
			attachment = null;
		};
	});

	function pickQuality(quality: Quality) {
		const element = video;
		const current = plan;
		if (!element || !current || !attachment) return;
		chosen = quality;
		attachment = changeQuality(element, attachment, current, quality, (message) => {
			problem = message;
		});
	}

	function teardown() {
		attachment?.detach();
		attachment = null;
	}

	function onPlay() {
		if (!playing) playback.started();
		playing = true;
		watch.begin();
		onplaystate?.(true);
	}

	function onPlaying() {
		if (started) return;
		started = true;
		const clip = watching;
		afterTheFrame(video, () => {
			if (clip !== watching) return;
			watch.release();
			void loadReplays(clip);
			onstarted?.();
		});
	}

	function onPause() {
		if (playing) playback.stopped();
		playing = false;
		watch.accumulate();
		onplaystate?.(false);
	}

	function onTimeUpdate() {
		if (!video) return;
		position = video.currentTime;
		onprogress?.(position);
		const back = abLoop.wrapAt(watching, position);
		if (back !== null) {
			video.currentTime = back;
			position = back;
		}
		if (playing) watch.tick();
	}

	function onMetadata() {
		duration = video?.duration ?? 0;
		ondurationknown?.(duration);
		if (resumed) return;
		resumed = true;
		if (!(startPaused || handover.take(watching)) && video) requestPlay(video);
		else void loadReplays(watching);
		const start = startAt(plan?.resume_ms, duration);
		if (video && start !== null) video.currentTime = start;
	}

	$effect(() => {
		const wanted = seekTo;
		if (!wanted || !video || duration <= 0) return;
		video.currentTime = Math.min(Math.max(wanted.ms / 1000, 0), duration);
	});

	function onEnded() {
		watch.accumulate();
		watch.ended();
		if (loop === 'loop_one') {
			void watch.closePass();
			if (video) {
				video.currentTime = 0;
				requestPlay(video);
			}
			return;
		}
		if (run.movesOnAfter(loop)) onplayedthrough?.();
	}

	function toggle() {
		if (!video) return;
		if (video.paused) requestPlay(video);
		else video.pause();
	}

	const press = new PicturePress({
		video: () => video,
		watching: () => watching,
		frame: () => frame,
		toggle,
		skip: (seconds) => {
			seekBy(seconds);
			echo(skipEcho(seconds));
		}
	});

	$effect(() => {
		if (compact || !frame) return;
		const on = playing;
		untrack(() => frame.plays(on));
		return () => frame.plays(false);
	});

	export function togglePlayback(): void {
		toggle();
	}

	export function jumpBy(seconds: number): void {
		seekBy(seconds);
	}

	export function toggleSound(): void {
		toggleMute();
	}

	export function isMuted(): boolean {
		return muted;
	}

	export function isPaused(): boolean {
		if (!video) return true;
		return resumed ? video.paused : startPaused;
	}

	export function goTo(seconds: number): void {
		if (video) seekVideoTo(video, Math.min(Math.max(seconds, 0), duration));
	}

	export function pictureSize(): { width: number; height: number } | null {
		if (!video || !video.videoWidth || !video.videoHeight) return null;
		return { width: video.videoWidth, height: video.videoHeight };
	}

	function seekBy(seconds: number) {
		if (!video) return;
		const length = Number.isFinite(video.duration) ? video.duration : duration;
		if (!(length > 0)) return;
		dropWaitingSeek(video);
		video.currentTime = Math.min(Math.max(video.currentTime + seconds, 0), length);
		frame?.wake();
	}

	const keys = new PlayerKeys({
		video: () => video,
		frame: () => frame,
		watching: () => watching,
		loop: () => loop,
		muted: () => muted,
		plan: () => plan,
		choosable: () => choosable,
		savable: () => savable,
		canOpen: () => Boolean(onopen),
		previous: () => onprevious,
		next: () => onnext,
		toggle,
		seekBy,
		toggleMute,
		resetZoom: () => press.view.reset(),
		setLoop,
		saveLoop: () => void saveLoop(),
		clipTheLast: (seconds) => void clipTheLast(seconds),
		randomize: () => void randomize(),
		pickQuality,
		markPoint,
		toMini,
		audioOffered: () => !compact && video !== null,
		echo,
		pressed: (which) => {
			if (which === 'repeat') repeatPresses += 1;
			else if (which === 'shuffle') shufflePresses += 1;
			else loopPresses += 1;
		}
	});

	export function remote(): Offerable {
		return {
			actions: keys.actions,
			state: () => ({
				playing: video ? !video.paused : false,
				position: video?.currentTime ?? 0,
				length: duration > 0 ? duration : null,
				file: id,
				volume: loudness.level,
				muted: video?.muted ?? muted,
				repeat: loop,
				shuffle: run.shuffle,
				loop_marks: pointA === null ? 0 : pointB === null ? 1 : 2,
				qualities: choosable ? (plan?.qualities ?? []).map((rung) => rung.label) : [],
				quality: choosable
					? (plan?.qualities ?? []).findIndex((rung) => rung.url === (chosen?.url ?? plan?.url))
					: null
			})
		};
	}

	function onKeydown(event: KeyboardEvent) {
		if (compact) return;
		if (taken(event)) return;
		pressed(event, keys.actions);
	}

	function onKeyup(event: KeyboardEvent) {
		if (compact) return;
		keys.keyup(event);
	}

	beforeNavigate((navigation) => {
		if (compact || page.state.asset !== watching) return;
		if (takeDismissal()) return;
		if (!video || video.paused || !popoutLeavesToMini()) return;
		const held = cornerClip(video, false);
		// quirk: SvelteKit rejects navigation.complete when the navigation is cancelled
		void navigation.complete.then(
			() => mini.open(held, inTheWindow()),
			() => undefined
		);
	});

	function toMini(bar = false) {
		if (compact || !video) return;
		video.muted = true;
		const held = isPaused();
		handPlace(frame?.element?.getBoundingClientRect() ?? null);
		mini.open(cornerClip(video, held), inTheWindow(), { handover: true, bar });
	}

	function cornerClip(element: HTMLVideoElement, paused: boolean) {
		const from = sittingPlace;
		return {
			id: watching,
			mediaType: 'video',
			art,
			sprite,
			poster,
			at: element.currentTime,
			paused,
			from
		};
	}

	function inTheWindow() {
		return { width: window.innerWidth, height: window.innerHeight };
	}

	const strip = $derived(usable(sprite) ? sprite : null);

	const mine = $derived(abLoop.owns(watching));
	const pointA = $derived(mine ? abLoop.a : null);
	const pointB = $derived(mine ? abLoop.b : null);
	const looping = $derived(mine && abLoop.running);
	const abLabel = $derived(mine ? abLoop.nextAction : 'Set the loop start');

	function markPoint() {
		if (!video) return;
		abLoop.mark(watching, video.currentTime);
	}

	let saving = $state(false);

	const savable = $derived(mine && abLoop.running && !saving);

	const choosable = $derived((plan?.qualities?.length ?? 0) > 1);

	async function saveLoop() {
		if (!savable || pointA === null || pointB === null) return;
		saving = true;
		const startMs = Math.round(pointA * 1000);
		const endMs = Math.round(pointB * 1000);
		const cut = await clipTheStretch(watching, startMs, endMs - startMs, { asLoop: true });
		saving = false;
		toasts.show(cut.made ? 'Saving the part you marked as a Loop' : cut.because, {
			tone: cut.made ? 'success' : 'error'
		});
	}

	async function clipTheLast(seconds: number) {
		if (!video) return;
		await keepTheLast(watching, video.currentTime, seconds);
	}

	let shotOpen = $state(false);

	let finding = $state(false);

	async function randomize() {
		if (finding) return;
		finding = true;
		try {
			const other = await api.get<components['schemas']['AssetSummary']>('/assets/random', {
				query: { avoiding: watching }
			});
			onopen?.(other.id, other.media_type === 'video' || other.media_type === 'gif');
		} catch {
			toasts.show('There are no other files to show');
		} finally {
			finding = false;
		}
	}

	let statsOpen = $state(false);

	function holdBar(event?: PointerEvent) {
		frame?.hold(event);
	}

	function releaseBar() {
		frame?.wake();
	}

	$effect(() => {
		if (frame && !frame.showing) {
			qualityOpen = false;
			keepOpen = false;
			shotOpen = false;
		}
	});

	function toggleMute() {
		if (!video) return;
		video.muted = !video.muted;
		muted = video.muted;
		void saveSettings({ [MUTED_KEY]: muted }).catch(() => {});
	}
</script>

<svelte:window onkeydown={onKeydown} onkeyup={onKeyup} />

<PlayerState
	{id}
	{failed}
	{scanQueued}
	{unasked}
	{plan}
	{compact}
	{overridden}
	{onnoframe}
	onretry={() => void load()}
	onoverride={() => (overridden = true)}
/>

{#if drawn}
	<!-- svelte-ignore a11y_media_has_caption: captions are not drawn yet; the file has none -->
	<video
		bind:this={video}
		{@attach letGo}
		{poster}
		draggable={draggable && !press.view.magnified}
		playsinline
		style:cursor={press.view.cursor}
		style:scale={press.view.scale}
		style:translate={press.view.offset}
		onplay={onPlay}
		onplaying={onPlaying}
		onpause={onPause}
		ontimeupdate={onTimeUpdate}
		onended={onEnded}
		onloadedmetadata={onMetadata}
		onvolumechange={() => (muted = video?.muted ?? false)}
		onwheel={(event) => press.wheel(event)}
		onpointerdown={(event) => press.grab(event)}
		onpointermove={(event) => press.drag(event)}
		onpointerup={(event) => press.view.release(event)}
		onpointercancel={(event) => press.view.release(event)}
		onclick={(event) => press.press(event)}
		ondblclick={() => press.pressTwice()}
	></video>

	{#if !compact}
		<PlayerBar
			{position}
			{duration}
			sheet={strip}
			sheetUrl={spriteUrl({ id: watching, art })}
			{replays}
			{pointA}
			{pointB}
			onseek={goTo}
			onmark={(which, seconds) => abLoop.moveTo(which, Math.min(Math.max(seconds, 0), duration))}
			{playing}
			onplay={toggle}
			onback={onprevious}
			onforward={onnext}
			backLabel={ACTS.previous}
			forwardLabel={ACTS.next}
			keyboard="player"
			{muted}
			volume={loudness.level}
			onmute={toggleMute}
			onvolume={(level) => loudness.set(level)}
			tray={clipControls}
			{trailing}
			onhold={holdBar}
			onrelease={releaseBar}
		/>
	{/if}

	<div class="player-progress" aria-hidden="true">
		<span class="elapsed" style:--level="{duration > 0 ? (position / duration) * 100 : 0}%"></span>
	</div>

	{#if statsOpen}
		<StatsPanel {file} {plan} {position} {duration} media={video} />
	{/if}
{/if}

{#if problem}
	<p class="reason">{problem}</p>
{/if}

{#snippet clipControls()}
	<PlayerDrawer
		{watching}
		{id}
		{video}
		{frame}
		{plan}
		{chosen}
		{choosable}
		canOpen={Boolean(onopen)}
		{abLabel}
		{looping}
		{savable}
		{saving}
		bind:keepOpen
		bind:shotOpen
		bind:qualityOpen
		bind:statsOpen
		onquality={pickQuality}
		onrandom={() => void randomize()}
		repeat={{ mode: loop, onpress: () => setLoop(nextLoopMode(loop)) }}
		shuffle={{ on: run.shuffle, onpress: () => toggleShuffle(watching) }}
		onmark={markPoint}
		onsave={() => void saveLoop()}
		onhold={holdBar}
		onrelease={releaseBar}
	/>
{/snippet}

{#if !compact}
	<PlayerEchoes
		{watching}
		{loop}
		{abLabel}
		{looping}
		{repeatPresses}
		{shufflePresses}
		{loopPresses}
		{keyed}
		{keyedPresses}
	/>
{/if}

{#snippet trailing()}
	<Separator vertical />
	<Tooltip label={ACTS.audioPlayer} shortcut={keyOf('audioPlayer', 'player')}>
		<Button
			tone="ghost"
			icon="cadence"
			aria-label={ACTS.audioPlayer}
			onclick={() => toMini(true)}
		/>
	</Tooltip>

	<Tooltip label={ACTS.miniPlayer} shortcut={keyOf('miniPlayer', 'player')}>
		<Button
			tone="ghost"
			icon="picture_in_picture"
			aria-label={ACTS.miniPlayer}
			onclick={() => toMini()}
		/>
	</Tooltip>

	<FullscreenButton keyboard="player" />
{/snippet}

<style>
	video {
		display: block;
		cursor: pointer;
	}

	.player-progress {
		block-size: var(--progress-line);
		--corner: calc(var(--frame-corner, 0px) / 1px);
		--thickness: calc(var(--progress-line) / 1px);
		inset-inline: calc(
			(
					var(--corner) -
						sqrt(
							max(
								0,
								var(--corner) * var(--corner) - (var(--corner) - var(--thickness)) *
									(var(--corner) - var(--thickness))
							)
						)
				) *
				1px
		);
	}

	.elapsed {
		display: block;
		block-size: 100%;
		inline-size: var(--level, 0%);
		background: var(--sift-accent);
	}

	.reason {
		margin: var(--space-3) 0 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
		text-align: center;
	}
</style>
