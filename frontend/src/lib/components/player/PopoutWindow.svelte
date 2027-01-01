<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import KeyEcho from '$lib/components/common/KeyEcho.svelte';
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
		at: number;
		paused: boolean;
	}

	let { asset: handed, at, paused }: Props = $props();

	type AssetDetail = components['schemas']['AssetDetail'];
	type Held = ReturnType<typeof heldOf> & { at?: number; paused?: boolean; byTheRun?: boolean };

	const link = new PageLink();
	const PLACE = { screen: 'corner' } as const;

	let held = $state.raw<Held | null>(null);
	let around = $state<Around>({ back: false, forward: false, goesOn: false });
	let player = $state<ReturnType<typeof Player> | null>(null);
	let playing = $state(false);
	let frameless = $state(false);
	let playedTo = $state(0);
	let length = $state(0);
	let chromeUp = $state(false);

	const concealed = $derived(held?.concealed === true);
	const showsPicture = $derived(
		held !== null && held.mediaType !== undefined && held.mediaType !== 'video'
	);
	const clip = $derived(held !== null && !concealed && !showsPicture);

	const endRule = () => ({ pictures: dwell.pictures, wraps: !dwell.stopsAtTheEnd });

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

	whenChanged(libraryChanges, () => {
		const id = held?.id;
		if (!id || concealed) return;
		void api.get(`/assets/${encodeURIComponent(id)}`).catch((error) => {
			if (isMissing(error) && held?.id === id) void bridge.closePopout();
		});
	});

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

	const still = newSitting();
	$effect(() => {
		const id = held !== null && showsPicture && !concealed ? held.id : null;
		untrack(() => {
			if (id === null) still.end();
			else if (still.on !== id) still.start(id, PLACE);
		});
	});
	onMount(() => () => still.end());

	let keyed = $state<Echo>(muteEcho(false));
	let keyedPresses = $state(0);

	async function save(id: string) {
		try {
			await saveToDevice(await api.get<AssetDetail>(`/assets/${encodeURIComponent(id)}`));
		} catch (error) {
			toasts.show("Sift couldn't save the file. Try again.", { tone: 'error', failure: error });
		}
	}

	const keys = panelKeys({
		isClip: () => clip,
		player: () => player,
		assetId: () => held?.id ?? null,
		docked: () => false,
		save: (id) => void save(id),
		expand: () => void bridge.closePopout(),
		echo: (what) => {
			keyed = what;
			keyedPresses += 1;
		},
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
				This file is hidden. Unlock Hidden with your PIN to see it.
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
