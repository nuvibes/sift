<script lang="ts">
	/* The player alone in a window of its own, kept above other windows in the Sift app: the file it
	   was handed, the corner panel's controls and keys, and the run walked by the page that opened
	   it (`$lib/player/popout-window`). Closing the window hands the file back to that page. */
	import { onMount, untrack } from 'svelte';
	import { Empty, KeyEcho } from '$lib/components/common';
	import { api, isMissing } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import { bridge } from '$lib/bridge';
	import { saveToDevice } from '$lib/capture/copy-out';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import { dwell } from '$lib/player/dwell.svelte';
	import { heldOf } from '$lib/player/mini.svelte';
	import { notGiven } from '$lib/player/not-given';
	import { PageLink, type Around } from '$lib/player/popout-window';
	import { takeShot } from '$lib/player/snapshot';
	import { newSitting } from '$lib/player/sitting.svelte';
	import { pressed, stepAsked } from '$lib/shell/shortcuts';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { muteEcho, type Echo } from '$lib/theater/echoes';
	import MiniOverlay from './MiniOverlay.svelte';
	import { panelKeys } from './mini-keys';
	import Player from './Player.svelte';
	import StillView from './StillView.svelte';

	interface Props {
		asset: string;
		/** The second it was handed at. */
		at: number;
		paused: boolean;
	}

	let { asset: handed, at, paused }: Props = $props();

	type AssetDetail = components['schemas']['AssetDetail'];
	/* `byTheRun`: the run brought it up, so a picture rests and moves on; an opened one waits. */
	type Held = ReturnType<typeof heldOf> & { at?: number; paused?: boolean; byTheRun?: boolean };

	const link = new PageLink();
	/* Sittings here are the corner's: the window is the corner panel, moved out of the page. */
	const PLACE = { screen: 'corner' } as const;

	let held = $state.raw<Held | null>(null);
	let around = $state<Around>({ back: false, forward: false, goesOn: false });
	let player = $state<ReturnType<typeof Player> | null>(null);
	let playing = $state(false);
	/** The player says something in place of the picture, and offers there what can be done. */
	let frameless = $state(false);
	let playedTo = $state(0);
	let length = $state(0);
	let chromeUp = $state(false);

	const concealed = $derived(held?.concealed === true);
	const showsPicture = $derived(
		held !== null && held.mediaType !== undefined && held.mediaType !== 'video'
	);
	const clip = $derived(held !== null && !concealed && !showsPicture);

	/* What the end of a file asks of the run, as the corner panel asks it. */
	const endRule = () => ({ pictures: dwell.pictures, wraps: !dwell.stopsAtTheEnd });

	/** Show a file: `not given` where the server refuses it, which the run then steps past. */
	async function show(
		id: string,
		from: Pick<Held, 'at' | 'paused' | 'byTheRun'> = {},
		which: 'the file' | 'the next file' | 'the previous file' = 'the file'
	): Promise<'not given' | undefined> {
		try {
			const file = await api.get<AssetDetail>(`/assets/${encodeURIComponent(id)}`);
			held = { ...heldOf(file), ...from };
			playedTo = from.at ?? 0;
			length = 0;
			link.showing(file.id);
			const answer = await link.ask('around', file.id, endRule());
			if (answer !== null && held?.id === file.id) around = answer.around;
		} catch (failure) {
			if (notGiven(failure)) return 'not given';
			toasts.show(`Sift couldn't open ${which}. Try again.`, { tone: 'error', failure });
		}
	}

	onMount(() => {
		void show(
			untrack(() => handed),
			untrack(() => ({ at: at > 0 ? at : undefined, paused }))
		).then((said) => {
			if (said === 'not given') void bridge.closePopout();
		});
	});

	/** Next, Back or the end of a file, asked of the page that keeps the run. */
	async function walk(what: 'forward' | 'back' | 'on') {
		const from = held?.id;
		if (!from) return;
		const which = what === 'back' ? 'the previous file' : 'the next file';
		const passed = new Set<string>();
		let gone: string | undefined;
		for (;;) {
			const answer = await link.ask(what, from, endRule(), gone);
			if (answer === null || held?.id !== from) return;
			if (answer.to === null || answer.to === from || passed.has(answer.to)) {
				around = answer.around;
				return;
			}
			if ((await show(answer.to, { byTheRun: what === 'on' }, which)) !== 'not given') return;
			gone = answer.to;
			passed.add(gone);
		}
	}

	/* A file deleted elsewhere closes the window, as it leaves the corner panel. */
	whenChanged(libraryChanges, () => {
		const id = held?.id;
		if (!id || concealed) return;
		void api.get(`/assets/${encodeURIComponent(id)}`).catch((error) => {
			if (isMissing(error) && held?.id === id) void bridge.closePopout();
		});
	});

	/* Handed back as the window goes, where it had got to. */
	onMount(() => {
		const goingAway = () => {
			if (held === null) return;
			link.handBack(held.id, playedTo, player?.isPaused() ?? !playing);
		};
		window.addEventListener('pagehide', goingAway);
		return () => {
			window.removeEventListener('pagehide', goingAway);
			link.close();
		};
	});

	/* A picture's sitting, as the corner panel keeps one: the window has no other. */
	const still = newSitting();
	$effect(() => {
		const id = held !== null && showsPicture && !concealed ? held.id : null;
		untrack(() => {
			if (id === null) still.end();
			else if (still.on !== id) still.start(id, PLACE);
		});
	});
	onMount(() => () => still.end());

	/* The panel's keys, the last one echoed over the picture. */
	let keyed = $state<Echo>(muteEcho(false));
	let keyedPresses = $state(0);

	async function save(id: string) {
		try {
			await saveToDevice(await api.get<AssetDetail>(`/assets/${encodeURIComponent(id)}`));
		} catch (error) {
			// A file missing from its folder is said by `saveToDevice`; this is the record unread.
			toasts.show("Sift couldn't save the file. Try again.", { tone: 'error', failure: error });
		}
	}

	const keys = panelKeys({
		isClip: () => clip,
		player: () => player,
		assetId: () => held?.id ?? null,
		docked: () => false,
		save: (id) => void save(id),
		/* Back into the app: closing the window hands the file back. */
		expand: () => void bridge.closePopout(),
		echo: (what) => {
			keyed = what;
			keyedPresses += 1;
		},
		/* A skip or the sound key is echoed over the picture and leaves the controls down. */
		flash: (after) => {
			if (after === 'adjust') return;
			flash();
			if (!pointerOn) stopFlashing();
		}
	});

	function onKeydown(event: KeyboardEvent) {
		if (pressed(event, keys)) return;
		const asked = stepAsked(event, { clip, clipSteps: false });
		if (asked === null) return;
		event.preventDefault();
		const forward = asked === 'next';
		if (forward ? around.forward : around.back) void walk(forward ? 'forward' : 'back');
	}

	/* The controls come with the pointer and go a second after it leaves, as on the panel. */
	const LINGER_MS = 1000;
	let hideTimer: ReturnType<typeof setTimeout> | null = null;
	let pointerOn = false;

	function flash() {
		if (hideTimer) clearTimeout(hideTimer);
		hideTimer = null;
		chromeUp = true;
	}

	function stopFlashing() {
		if (hideTimer) clearTimeout(hideTimer);
		hideTimer = setTimeout(() => (chromeUp = false), LINGER_MS);
	}

	onMount(() => () => {
		if (hideTimer) clearTimeout(hideTimer);
	});

	/* A right-click on the picture copies the frame on screen: the flash, then a toast. */
	function copyFrame(event: MouseEvent) {
		event.preventDefault();
		if (held === null || concealed || frameless) return;
		const on = event.target instanceof Element ? event.target : null;
		if (on?.closest('button, a, input') != null) return;
		const frame = event.currentTarget as HTMLElement;
		const video = clip ? frame.querySelector('video') : null;
		const still = clip
			? null
			: frame.querySelector<HTMLImageElement | HTMLCanvasElement>('canvas, img');
		if (video === null && still === null) return;
		void takeShot('frame', { video, still, stage: null, of: held.id, copies: true });
	}
</script>

<svelte:window onkeydown={onKeydown} />

<!-- svelte-ignore a11y_no_static_element_interactions: the handlers only wake the controls; the
     buttons carry the keyboard. -->
<div
	class="popout"
	onpointerenter={() => {
		pointerOn = true;
		flash();
	}}
	onpointermove={() => {
		pointerOn = true;
		flash();
	}}
	onpointerleave={() => {
		pointerOn = false;
		stopFlashing();
	}}
	onfocusin={flash}
	onfocusout={stopFlashing}
	oncontextmenu={copyFrame}
>
	{#if held && concealed}
		<div class="veiled">
			<Empty scope="block" icon="visibility_off">
				This file is hidden. Unlock Hidden with your PIN to see the file.
			</Empty>
		</div>
	{:else if held && showsPicture}
		<StillView
			id={held.id}
			mediaType={held.mediaType}
			compact
			onplayedthrough={around.goesOn ? () => void walk('on') : undefined}
			reachedByRun={held.byTheRun === true}
		/>
	{:else if held}
		{#key held.id}
			<Player
				bind:this={player}
				id={held.id}
				poster={held.poster}
				sprite={held.sprite}
				art={held.art}
				compact
				startPaused={held.paused ?? false}
				onprogress={(seconds) => (playedTo = seconds)}
				onplaystate={(running) => (playing = running)}
				onnoframe={(without) => (frameless = without)}
				ondurationknown={(seconds) => (length = seconds)}
				seekTo={held.at ? { ms: held.at * 1000 } : null}
				onplayedthrough={around.goesOn ? () => void walk('on') : undefined}
				place={PLACE}
			/>
		{/key}
	{/if}
	<MiniOverlay
		asset={held}
		clip={clip && !frameless}
		bar={false}
		showing={chromeUp}
		plan={null}
		{playing}
		{player}
		{playedTo}
		{length}
		around={{ back: around.back, forward: around.forward }}
		edges={held !== null}
		onwalk={(forward) => void walk(forward ? 'forward' : 'back')}
	/>
	<div class="key-echoes">
		<KeyEcho
			icon={keyed.icon}
			label={keyed.label}
			detail={keyed.detail}
			muted={keyed.muted}
			press={keyedPresses}
		/>
	</div>
</div>

<style>
	/* The whole window is the picture: the window's own frame is its edge and its handle. */
	.popout {
		position: absolute;
		inset: 0;
		background: var(--sift-bg);
		overflow: hidden;
	}

	.popout :global(:is(video, img, canvas)) {
		inline-size: 100%;
		block-size: 100%;
		object-fit: contain;
	}

	.popout :global(.player-progress) {
		position: absolute;
		inset-block-end: 0;
		z-index: 3;
	}

	.veiled {
		display: grid;
		place-items: center;
		block-size: 100%;
		/* Clear of the arrows at the picture's edges: their inset, their size and a gap. */
		padding: var(--space-4) calc(var(--space-2) + var(--control-height) + var(--space-2));
	}

	.key-echoes {
		position: absolute;
		inset-block-start: var(--space-2);
		inset-inline-start: var(--space-2);
		z-index: 5;
		pointer-events: none;
	}
</style>
