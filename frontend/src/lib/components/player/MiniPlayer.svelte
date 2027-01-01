<script lang="ts">
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { offerViewer } from '$lib/remote/offer.svelte';
	import { onMount, untrack } from 'svelte';
	import { arrive } from '$lib/shell/motion.svelte';
	import { handPlace, screenChanges, stageTransition, takePlace } from './motion';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import KeyEcho from '$lib/components/common/KeyEcho.svelte';
	import PressSize from '$lib/components/common/PressSize.svelte';
	import Withheld from '$lib/components/common/Withheld.svelte';
	import { answerTheWindow, keepOnTop, offersWindow } from '$lib/player/popout-window';
	import { muteEcho, type Echo } from '$lib/theater/echoes';
	import Player from './Player.svelte';
	import MiniBar from './MiniBar.svelte';
	import AudioBeside from './AudioBeside.svelte';
	import { beside, standsBeside, tightAt } from '$lib/theater/beside.svelte';
	import { wallChrome } from '$lib/theater/chrome.svelte';
	import MiniOverlay from './MiniOverlay.svelte';
	import { inThePage } from './in-the-page';
	import { standsAtTheFoot } from '$lib/shell/foot-stack';
	import { inTheCorner, newSitting } from '$lib/player/sitting.svelte';
	import type { PlaybackPlan } from '$lib/player/playback';
	import StillView from './StillView.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { handover, heldOf, mini, shapedTo } from '$lib/player/mini.svelte';
	import { notGiven, passBy } from '$lib/player/not-given';
	import { panelDrag, within } from './mini-drag';
	import {
		canStepBack,
		canStepForward,
		leaveAssetPanel,
		lookAhead,
		playOn,
		reopenAsset,
		runGoesOn,
		stepBack,
		stepForward,
		takeRecord
	} from '$lib/player/asset-view';
	import { dwell } from '$lib/player/dwell.svelte';
	import { run } from '$lib/player/run.svelte';
	import TheaterWall from '$lib/components/theater/TheaterWall.svelte';
	import { showing as theater } from '$lib/theater/wall.svelte';
	import { pressed, stepAsked } from '$lib/shell/shortcuts';
	import { panelKeys } from './mini-keys';
	import { api, isMissing } from '$lib/api/client';
	import { firstClip, type Onward } from './audio-run';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import { saveToDevice } from '$lib/capture/copy-out';
	import type { components } from '$lib/api/schema';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { ACTS, keyOf } from '$lib/player/acts';

	const KEEP_ON_TOP =
		'Keep watching while you use other apps. The player stays on top of your other windows.';

	const asset = $derived(mini.asset);

	const corner = $derived(inTheCorner(asset?.from));

	const showsPicture = $derived(
		asset !== null && asset.mediaType !== undefined && asset.mediaType !== 'video'
	);

	const concealed = $derived(asset?.concealed === true);

	whenChanged(libraryChanges, () => {
		const id = asset?.id;
		if (!id || concealed) return;
		void api.get(`/assets/${id}`).catch((error) => {
			if (isMissing(error) && mini.asset?.id === id) mini.close();
		});
	});
	const holding = $derived.by(() => {
		if (mini.wall) return 'Theater';
		if (concealed) return 'Hidden';
		if (showsPicture) return 'Showing';
		if (frameless) return 'Not playing';
		return playing ? 'Playing' : 'Paused';
	});

	let playedTo = $state(0);

	const openFullSize = $derived(
		asset !== null && (page.state.asset === asset.id || page.url.pathname === `/asset/${asset.id}`)
	);

	let leaving = false;

	$effect(() => {
		if (!openFullSize) {
			if (mini.handover) mini.left();
			leaving = false;
			return;
		}
		if (!mini.handover) {
			mini.close();
			return;
		}
		if (leaving) return;
		leaving = true;
		untrack(() => {
			leaveAssetPanel();
		});
	});

	const still = newSitting();

	$effect(() => {
		const showing = asset !== null && showsPicture && !concealed ? asset : null;
		untrack(() => {
			if (showing === null) {
				still.end();
				return;
			}
			if (still.on === showing.id) return;
			const handed = showing.sitting;
			if (handed && handed.asset === showing.id) still.resume(handed);
			else still.start(showing.id, inTheCorner(showing.from));
		});
	});

	onMount(() => {
		const onLeave = () => still.end();
		window.addEventListener('pagehide', onLeave);
		return () => {
			window.removeEventListener('pagehide', onLeave);
			still.end();
		};
	});

	onMount(() => {
		const onResize = () => mini.reflow(within());
		window.addEventListener('resize', onResize);
		return () => window.removeEventListener('resize', onResize);
	});

	function shapeOf(): number | undefined {
		if (mini.wall) return undefined;
		const size = showsPicture ? picture?.pictureSize() : player?.pictureSize();
		if (!size || size.width <= 0 || size.height <= 0) return undefined;
		return size.width / size.height;
	}

	const { begin, drag, end } = panelDrag(shapeOf);

	function expand(fill = false) {
		if (!asset) return;
		const returning = asset.id;
		const at = Math.round(playedTo * 1000);
		const held = player?.isPaused() ?? false;
		handPlace(panel?.getBoundingClientRect() ?? null);
		mini.close();
		if (held) handover.wasPaused(returning);
		if (fill) handover.fillsTheScreen(returning);
		reopenAsset(returning, at > 0 ? at : undefined);
	}

	function popOut() {
		if (!asset) return;
		const paused = player?.isPaused() ?? false;
		const at = showsPicture ? 0 : playedTo;
		void keepOnTop({ asset: asset.id, at, paused, shape: shapeOf() ?? null });
	}
	onMount(answerTheWindow);

	function backToWall() {
		mini.close();
		void goto(resolve('/theater'));
	}

	const somethingElsePlaying = $derived(
		page.state.asset !== undefined ||
			page.url.pathname.startsWith('/asset/') ||
			page.url.pathname === '/theater'
	);

	async function save(id: string) {
		try {
			const file = await api.get<components['schemas']['AssetDetail']>(`/assets/${id}`);
			await saveToDevice(file);
		} catch (error) {
			toasts.show("Sift couldn't save the file. Try again.", { tone: 'error', failure: error });
		}
	}

	const around = $derived(
		asset
			? { back: canStepBack(asset.id), forward: canStepForward(asset.id) }
			: { back: false, forward: false }
	);

	async function walk(forward: boolean) {
		if (!asset) return;
		const onward = forward ? stepForward : stepBack;
		await step(await onward(asset.id), onward);
	}

	const pictures = $derived(dwell.pictures && !mini.bar);
	const goesOn = $derived(asset !== null && runGoesOn(asset.id, { pictures }));

	const endRule = () => ({ pictures, wraps: !dwell.stopsAtTheEnd });

	async function playedThrough() {
		const from = asset?.id;
		if (!from) return;
		const next = await playOn(from, endRule());
		if (next !== from && asset?.id === from) await step(next, (at) => playOn(at, endRule()), true);
	}

	let byTheRun = $state.raw<typeof mini.asset>(null);

	function started() {
		if (asset && goesOn && run.movesOnAfter(dwell.mode)) lookAhead(asset.id, endRule());
	}

	async function recordOf(id: string) {
		const held = takeRecord(id);
		if (held && !held.stale) return held.record;
		return api.get<components['schemas']['AssetDetail']>(`/assets/${id}`);
	}

	async function step(id: string | null, onward: Onward, byRun = false) {
		const from = asset?.id;
		const passed = new Set<string>();
		let next = id;
		while (next && next !== from && !passed.has(next)) {
			let reading = next;
			const read = (one: string) => recordOf((reading = one));
			try {
				const file = mini.bar ? await firstClip(next, onward, read) : await read(next);
				if (!file || (passed.size > 0 && asset?.id !== from)) return;
				mini.open(heldOf(file), { width: window.innerWidth, height: window.innerHeight });
				byTheRun = byRun ? mini.asset : null;
				return;
			} catch (failure) {
				if (!notGiven(failure)) {
					toasts.show(
						onward === stepBack
							? "Sift couldn't open the previous file. Try again."
							: "Sift couldn't open the next file. Try again.",
						{ tone: 'error', failure }
					);
					return;
				}
				passed.add(reading);
				passBy(reading);
				if (from === undefined || asset?.id !== from) return;
				next = await onward(from);
			}
		}
	}

	let keyed = $state<Echo>(muteEcho(false));
	let keyedPresses = $state(0);

	function echo(what: Echo): void {
		keyed = what;
		keyedPresses += 1;
	}

	const keys = panelKeys({
		isClip,
		player: () => player,
		assetId: () => asset?.id ?? null,
		docked: () => docked,
		save: (id) => void save(id),
		expand,
		echo,
		flash
	});

	function isClip(): boolean {
		return asset !== null && !concealed && !showsPicture;
	}

	function onKeydown(event: KeyboardEvent) {
		if (!mini.showing || somethingElsePlaying) return;
		if (pressed(event, keys)) return;
		const asked = stepAsked(event, { clip: isClip(), clipSteps: false });
		if (asked !== null) {
			event.preventDefault();
			if (asked === 'next' ? around.forward : around.back) void walk(asked === 'next');
		}
	}

	onMount(() => {
		window.addEventListener('keydown', onKeydown);
		return () => window.removeEventListener('keydown', onKeydown);
	});

	const LINGER_MS = 1000;

	const showControl = $derived(mini.chromeUp);
	let playing = $state(false);
	let frameless = $state(false);

	function withoutAFrame(without: boolean): void {
		frameless = without;
		if (without) playing = false;
	}

	const docked = $derived(phoneWidth.yes && !mini.wall);

	const besideBar = $derived(
		mini.bar &&
			!docked &&
			asset !== null &&
			page.url.pathname === '/theater' &&
			(beside.foot?.barWide ?? 0) > 0
	);
	const tight = $derived(besideBar && tightAt(beside.foot?.spare ?? 0));

	const transportHolds = $derived(!docked || (!showsPicture && !concealed));

	const DOCKED_STRIP = 'calc(2 * var(--touch-target) + var(--space-2))';

	let hideTimer: ReturnType<typeof setTimeout> | null = null;
	let length = $state(0);
	let player = $state<ReturnType<typeof Player> | null>(null);
	let plan = $state<PlaybackPlan | null>(null);
	let picture = $state<ReturnType<typeof StillView> | null>(null);

	$effect(() => {
		if (!concealed) return;
		playing = false;
		playedTo = 0;
		length = 0;
		plan = null;
	});

	const holdsAFile = $derived(asset !== null && !mini.wall);
	$effect(() => {
		if (!holdsAFile) return;
		return untrack(() => offerViewer(() => player?.remote() ?? picture?.remote() ?? null));
	});

	let shapedFor: string | null = null;

	function takeTheShapeOf(size: { width: number; height: number }) {
		const held = asset?.id;
		if (!held || mini.wall || size.width <= 0 || size.height <= 0) return;
		mini.takesTheShape(size.width / size.height);
		if (shapedFor === held) return;
		shapedFor = held;
		const room = within();
		mini.settle(shapedTo(mini.place, size, room), room);
	}

	function flash() {
		if (hideTimer) clearTimeout(hideTimer);
		hideTimer = null;
		mini.chromeUp = true;
	}

	function stopFlashing() {
		if (hideTimer) clearTimeout(hideTimer);
		hideTimer = setTimeout(() => (mini.chromeUp = false), LINGER_MS);
	}

	onMount(() => () => {
		if (hideTimer) clearTimeout(hideTimer);
	});

	function docks(node: Element) {
		return docked
			? arrive(node, { y: 16, pace: 'base', spring: true })
			: stageTransition(node, { from: takePlace });
	}

	let panel = $state<HTMLElement | null>(null);
</script>

{#if (asset || mini.wall) && !openFullSize}
	<!-- svelte-ignore a11y_no_noninteractive_element_interactions: the handlers only WAKE the
	     panel's chrome, and they are on the panel because the header lies over the picture. The focus
	     pair is the keyboard's way to wake it, so Tab never lands on an invisible control. -->
	<section
		class="mini"
		class:bar={mini.bar || docked}
		class:docked
		class:bare={!transportHolds}
		class:beside={besideBar}
		class:tight
		class:quiet={besideBar && !wallChrome.up}
		data-beside-bar={besideBar ? '' : undefined}
		transition:docks
		bind:this={panel}
		use:screenChanges={{ key: mini.bar || docked, fade: true }}
		{@attach mini.bar && !docked && !besideBar ? inThePage : null}
		{@attach besideBar ? standsBeside : null}
		{@attach (mini.bar || docked) && asset !== null ? standsAtTheFoot('player') : null}
		aria-label={mini.bar ? 'Audio player' : 'Mini player'}
		onpointerenter={flash}
		onpointermove={flash}
		onpointerleave={stopFlashing}
		onfocusin={flash}
		onfocusout={stopFlashing}
		style:--mini-x="{mini.place.x}px"
		style:--mini-y="{mini.place.y}px"
		style:--mini-w="{mini.place.width}px"
		style:--mini-h="{mini.place.height}px"
		style:--docked-strip={DOCKED_STRIP}
	>
		<header
			class="grip"
			class:showing={showControl}
			role="toolbar"
			aria-label="Move the mini player"
			tabindex="-1"
			onpointerdown={(event) => begin('move', event)}
			onpointermove={drag}
			onpointerup={end}
			onpointercancel={end}
		>
			<PressSize size="small">
				<Tooltip label={ACTS.fullSize} shortcut={keyOf('fullSize', 'mini')}>
					<Button
						tone="ghost"
						icon="open_in_full"
						aria-label={ACTS.fullSize}
						onclick={mini.wall ? backToWall : () => expand()}
					/>
				</Tooltip>
				<span class="what">{holding}</span>
				{#if asset !== null && !mini.wall && !concealed && !showsPicture}
					<Tooltip label={ACTS.audioPlayer} shortcut={keyOf('audioPlayer', 'mini')}>
						<Button
							tone="ghost"
							icon="cadence"
							aria-label={ACTS.audioPlayer}
							onclick={() => mini.toBar()}
						/>
					</Tooltip>
				{/if}
				{#if asset !== null && !mini.wall && !concealed && offersWindow()}
					<Hint heading={ACTS.keepOnTop} sentence={KEEP_ON_TOP}>
						<Button tone="ghost" icon="keep" aria-label={ACTS.keepOnTop} onclick={popOut} />
					</Hint>
				{/if}
				<Tooltip label={ACTS.close}>
					<Button tone="ghost" icon="close" aria-label={ACTS.close} onclick={() => mini.close()} />
				</Tooltip>
			</PressSize>
		</header>

		{#if besideBar && asset}
			<AudioBeside
				{tight}
				{concealed}
				{playing}
				{player}
				{around}
				onwalk={(forward) => void walk(forward)}
				onexpand={() => expand()}
			/>
		{:else if (mini.bar || docked) && asset}
			<MiniBar
				{asset}
				{docked}
				{transportHolds}
				{concealed}
				{showsPicture}
				{holding}
				{playing}
				{player}
				{around}
				onwalk={(forward) => void walk(forward)}
				onexpand={() => expand()}
				{playedTo}
				{length}
			/>
		{/if}

		<!-- svelte-ignore a11y_no_static_element_interactions: the panel's buttons carry the keyboard,
		     and `I` does the same from anywhere. -->
		<div
			class="screen"
			class:walled={mini.wall}
			ondblclick={mini.wall ? undefined : () => expand()}
		>
			{#if mini.wall}
				{#if theater.wall}
					<TheaterWall wall={theater.wall} />
				{/if}
			{:else if asset && concealed && (mini.bar || docked)}
				<Withheld label="Hidden" />
			{:else if asset && concealed}
				<div class="veiled">
					<Empty scope="block" icon="visibility_off">
						This file is hidden. Unlock Hidden with your PIN to see it.
					</Empty>
				</div>
			{:else if asset && showsPicture}
				<StillView
					bind:this={picture}
					id={asset.id}
					mediaType={asset.mediaType}
					compact
					onpicturesize={takeTheShapeOf}
					onplayedthrough={goesOn ? () => void playedThrough() : undefined}
					reachedByRun={byTheRun !== null && byTheRun === asset}
				/>
			{:else if asset}
				<Player
					bind:this={player}
					id={asset.id}
					poster={asset.poster}
					sprite={asset.sprite}
					art={asset.art}
					compact
					startPaused={asset.paused ?? false}
					onprogress={(seconds) => (playedTo = seconds)}
					onplaystate={(running) => (playing = running)}
					onnoframe={withoutAFrame}
					ondurationknown={(seconds) => {
						length = seconds;
						const size = player?.pictureSize();
						if (size) takeTheShapeOf(size);
					}}
					seekTo={asset.at ? { ms: asset.at * 1000 } : null}
					onplayedthrough={goesOn ? () => void playedThrough() : undefined}
					onstarted={started}
					place={corner}
					onplan={(next) => (plan = next)}
				/>
			{/if}
			<MiniOverlay
				{asset}
				clip={asset !== null && !mini.wall && !concealed && !showsPicture && !frameless}
				bar={mini.bar || docked}
				showing={showControl}
				{plan}
				{playing}
				{player}
				{playedTo}
				{length}
				{around}
				edges={asset !== null && !mini.wall}
				onwalk={(forward) => void walk(forward)}
			/>
		</div>

		<div class="key-echoes">
			<KeyEcho
				icon={keyed.icon}
				label={keyed.label}
				detail={keyed.detail}
				muted={keyed.muted}
				press={keyedPresses}
			/>
		</div>
		{#each ['nw', 'ne', 'sw', 'se', 'n', 's', 'e', 'w'] as const as grip (grip)}
			<span
				class="corner {grip}"
				aria-hidden="true"
				onpointerdown={(event) => begin(grip, event)}
				onpointermove={drag}
				onpointerup={end}
				onpointercancel={end}
			></span>
		{/each}
	</section>
{/if}

<style>
	.mini {
		--grip-band: 28px;
		position: fixed;
		inset-block-start: var(--mini-y);
		inset-inline-start: var(--mini-x);
		inline-size: var(--mini-w);
		block-size: var(--mini-h);
		z-index: var(--z-mini-player);
		display: block;
		overflow: hidden;
		--frame-corner: var(--radius-md);
		border-radius: var(--frame-corner);
		background: var(--sift-bg);
		box-shadow: var(--elev-3);
	}

	.key-echoes {
		position: absolute;
		inset-block-start: calc(var(--grip-band) + var(--space-2));
		inset-inline-start: var(--space-2);
		z-index: 5;
		pointer-events: none;
	}

	.mini.bar .key-echoes {
		grid-area: start;
		inset-block-start: 50%;
		inset-inline-start: 0;
		translate: 0 -50%;
	}

	.mini::after {
		content: '';
		position: absolute;
		inset: 0;
		border-radius: inherit;
		border: 1px solid var(--sift-line);
		pointer-events: none;
		z-index: 2;
	}

	.grip {
		position: absolute;
		inset: 0 0 auto 0;
		z-index: 4;
		display: flex;
		align-items: center;
		gap: var(--space-1);
		padding-inline: var(--space-2);
		block-size: var(--grip-band);
		background: color-mix(in oklab, var(--sift-bg) 70%, transparent);
		cursor: move;
		user-select: none;
		touch-action: none;
		opacity: 0;
		transition: opacity var(--dur-base) var(--ease);
	}

	.grip.showing {
		opacity: 1;
		transition: opacity var(--dur-fast) var(--ease);
	}

	.grip :global(button) {
		position: relative;
		z-index: 6;
	}

	.grip :global(button:hover:not(:disabled)) {
		background: none;
		color: var(--sift-ink);
		scale: 1.12;
	}

	.grip :global(button) {
		transition:
			color var(--dur-instant) var(--ease),
			scale var(--dur-instant) var(--ease);
	}

	:global(:root[data-motion='reduce']) .grip :global(button) {
		transition: none;
	}

	.what {
		flex: 1;
		min-inline-size: 0;
		font: var(--text-label);
		padding-block: var(--space-1);
		color: var(--sift-ink-2);
		text-align: center;
		overflow: hidden;
		white-space: nowrap;
		text-overflow: ellipsis;
	}

	.screen {
		position: relative;
		block-size: 100%;
		min-block-size: 0;
		background: var(--sift-bg);
	}

	.veiled {
		display: grid;
		place-items: center;
		block-size: 100%;
		padding: var(--space-4) calc(var(--space-2) + var(--control-height) + var(--space-2));
	}

	.screen.walled {
		display: flex;
	}

	.screen :global(:is(video, img, canvas)) {
		inline-size: 100%;
		block-size: 100%;
		object-fit: contain;
		/* quirk: Chromium leaves a bright line along the curves of a rounded parent that clips a video */
		border-radius: var(--radius-md);
	}

	.screen :global(.player-progress) {
		position: absolute;
		inset-block-end: 0;
		z-index: 3;
		opacity: 1;
		transition: opacity var(--dur-fast) var(--ease);
	}

	.screen:has(:global(.timeline-slot.showing)) :global(.player-progress) {
		opacity: 0;
	}

	:global(:root[data-motion='reduce']) .grip,
	:global(:root[data-motion='reduce']) .mini.bar.beside,
	:global(:root[data-motion='reduce']) .screen :global(.player-progress) {
		transition: none;
	}

	.corner {
		position: absolute;
		inline-size: var(--space-4);
		block-size: var(--space-4);
		touch-action: none;
		z-index: 5;
	}

	.nw {
		inset: 0 auto auto 0;
		cursor: nwse-resize;
	}

	.ne {
		inset: 0 0 auto auto;
		cursor: nesw-resize;
	}

	.sw {
		inset: auto auto 0 0;
		cursor: nesw-resize;
	}

	.se {
		inset: auto 0 0 auto;
		cursor: nwse-resize;
	}

	.n,
	.s {
		inset-inline: 16px;
		inline-size: auto;
		block-size: var(--space-2);
		cursor: ns-resize;
	}

	.n {
		inset-block-start: 0;
	}

	.s {
		inset-block-end: 0;
	}

	.e,
	.w {
		inset-block: 16px;
		block-size: auto;
		inline-size: var(--space-2);
		cursor: ew-resize;
	}

	.w {
		inset-inline-start: 0;
	}

	.e {
		inset-inline-end: 0;
	}

	.mini.bar {
		--frame-corner: var(--radius-xl);
		--bar-picture: calc(var(--touch-target) * 16 / 9);
		--bar-room: calc(var(--frame-w, 100%) - var(--drawer-beside, 0px));
		inset-block-start: auto;
		inset-block-end: var(--space-4);
		inset-inline-start: calc(var(--frame-x, 0px) + var(--bar-room) / 2);
		translate: -50% 0;
		inline-size: min(800px, calc(var(--bar-room) - var(--space-8)));
		block-size: auto;
		padding: var(--space-2) var(--space-3);
		overflow: visible;
		display: grid;
		grid-template-columns: auto auto auto minmax(0, 1fr) auto;
		grid-template-rows: auto auto;
		grid-template-areas:
			'line line line line line'
			'. start transport ends .';
		align-items: center;
		column-gap: var(--space-3);
		row-gap: var(--space-1);
		border: 1px solid var(--sift-line);
		background: var(--sift-scrim);
		backdrop-filter: blur(var(--blur-glass));
		box-shadow: none;
	}

	.mini.bar:not(.docked)::after {
		display: none;
	}

	:global(:root:has(.frame > .frame-footer)) .mini.bar:not(.beside, .docked) {
		inset-block-end: calc(var(--page-footer-height) + var(--space-4));
	}

	.mini.bar.beside {
		inset-block-end: calc(var(--wall-below, 0px) + var(--space-4));
		inset-inline-start: calc(
			var(--wall-centre, 50%) + var(--side, -1) * (var(--bar-wide, 0px) + var(--space-3)) / 2 -
				var(--beside-wide, 0px) / 2
		);
		translate: var(--dragged, 0px) 0;
		inline-size: auto;
		min-block-size: var(--bar-tall, auto);
		grid-template-columns: repeat(4, auto);
		grid-template-rows: auto;
		grid-template-areas: 'grip start transport ends';
		transition:
			inset-inline-start var(--dur-base) var(--ease),
			opacity var(--dur-slow) var(--ease);
	}

	.mini.bar.beside.tight {
		grid-template-columns: repeat(3, auto);
		grid-template-areas: 'grip transport ends';
	}

	.mini.bar.beside.tight .screen {
		display: none;
	}

	.mini.bar.beside.quiet {
		opacity: 0;
	}

	.mini.docked {
		inset-block-end: calc(
			var(--tab-bar-height) + var(--safe-bottom) + var(--space-2) + var(--foot-under-player, 0px)
		);
		inset-inline: calc(var(--space-2) + var(--safe-left)) calc(var(--space-2) + var(--safe-right));
		inline-size: auto;
		translate: none;
		block-size: var(--docked-strip);
		grid-template-rows: var(--touch-target) minmax(0, 1fr);
		row-gap: 0;
		padding-block: var(--space-1);
		border: none;
		background: var(--sift-scrim-strong);
		box-shadow: var(--elev-3);
		grid-template-columns: auto minmax(0, 1fr) auto auto;
		grid-template-areas:
			'line line line line'
			'picture title transport ends';
	}

	:global(:root:has(.frame > .frame-footer)) .mini.docked {
		inset-block-end: calc(
			var(--tab-bar-height) + var(--safe-bottom) + var(--page-footer-height) + var(--space-2) +
				var(--foot-under-player, 0px)
		);
	}

	.mini.docked.bare {
		grid-template-columns: auto minmax(0, 1fr) auto;
		grid-template-areas:
			'line line line'
			'picture title ends';
	}

	.mini.bar .grip,
	.mini.bar .corner,
	.mini.bar .screen :global(.player-progress) {
		display: none;
	}

	.mini.bar .screen {
		grid-area: start;
		inline-size: var(--bar-picture);
		block-size: var(--touch-target);
		overflow: hidden;
		border-radius: var(--radius-sm);
	}

	.mini.docked .screen,
	.mini.docked .key-echoes {
		grid-area: picture;
	}
</style>
