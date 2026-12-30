<script lang="ts">
	/* LIVE: nothing moves it (only its own download changes it, and it is read again when that ends) */
	/* Every model in one press: suggested on Browse to the admin of a new install, kept in
	   Settings > Performance under Models. Nothing downloads until the press. */
	import { onMount, untrack } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import { Button, Drawer, Hint, Panel, Problem, ProgressBar } from '$lib/components/common';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { askAgainWhile } from '$lib/settings-ui/ask-again.svelte';
	import { STILL_CHECKING } from '$lib/settings-ui/still-checking';
	import { saveSettings } from '$lib/settings-ui/settings';
	import { session } from '$lib/shell/session.svelte';
	import { size } from '$lib/library/facts';
	import { modelsWatch } from '$lib/jobs/models-all.svelte';
	import type { ModelsOfferView as Offer } from './models-offer';
	import { momentary } from '$lib/tips/greyed';

	/** The server's key for the answer to the suggestion. */
	const SUGGEST_KEY = 'performance.suggest_models';

	let {
		placed,
		fresh = true,
		settled = $bindable(false)
	}: {
		/** Browse draws the suggestion; Settings draws the same press as a part of its pane. */
		placed: 'browse' | 'settings';
		/** On Browse, whether this is a new library (no folders yet): only there is it suggested. */
		fresh?: boolean;
		/** Written here: the offer has been read, and nothing of it is on the screen. */
		settled?: boolean;
	} = $props();

	let offer = $state<Offer | null>(null);
	let asked = $state(false);
	let busy = $state(false);
	let problem = $state<string | null>(null);
	/* On a phone, the sheet the line opens. */
	let open = $state(false);

	async function read(): Promise<void> {
		if (!session.isAdmin) {
			asked = true;
			return;
		}
		try {
			offer = await api.get<Offer>('/performance/models');
		} catch {
			// Not known, so not suggested: a press over an unknown state is a guess.
			offer = null;
		} finally {
			asked = true;
		}
	}

	/* On Browse, only a new library or a running press can draw anything of the answer. */
	const wanted = $derived(placed === 'settings' || fresh || modelsWatch.running);

	/* Read as it opens and again as a press ends: what is here and what is on changed. */
	$effect(() => {
		void modelsWatch.outcome;
		if (wanted) untrack(() => void read());
		else asked = true;
	});

	onMount(() => {
		// A press made on another screen, or before a reload or a restart, runs on. The queue is
		// an admin's to see: a guest's Browse asks it nothing.
		if (session.isAdmin) void modelsWatch.resume();
	});

	/* Whether the GPU needs support is still being checked: the press waits for the whole offer. */
	const checking = $derived(offer?.device_checking === true);
	askAgainWhile(
		() => checking && shown && !busy,
		async () => {
			const drawn = offer;
			const read = await api.get<Offer>('/performance/models');
			// A press meanwhile has its own, newer answer.
			if (offer === drawn && !busy) offer = read;
		}
	);

	const missing = $derived(offer ? offer.pieces.filter((one) => !one.installed) : []);
	const gpu = $derived(offer?.gpu && offer.gpu.available ? offer.gpu : null);
	const running = $derived(modelsWatch.running || offer?.running === true);
	const failed = $derived(
		!running && modelsWatch.outcome !== null && modelsWatch.state !== 'done'
			? modelsWatch.outcome
			: null
	);

	/** On Browse, only where it is suggested; in Settings, whenever there is anything to take. */
	const shown = $derived(
		offer !== null &&
			session.isAdmin &&
			(placed === 'settings'
				? missing.length > 0 || gpu !== null || running
				: offer.suggested && (fresh || running))
	);

	$effect(() => {
		settled = asked && !shown;
	});

	/** The bytes a line's size stands for once it is rounded as `size` rounds it. */
	function asSaid(bytes: number): number {
		const unit = 1000 ** Math.floor(Math.log10(Math.max(1, bytes)) / 3);
		const step = bytes / unit < 10 ? unit / 10 : unit;
		return Math.round(bytes / step) * step;
	}

	/* Each line's bytes still to download, and the total as the sum of the lines as each is said,
	   so the figures on screen add up. */
	const lines = $derived([
		...missing.map((one) => one.download_bytes),
		...(gpu ? [gpu.download_bytes] : [])
	]);
	const total = $derived(size(lines.reduce((sum, bytes) => sum + asSaid(bytes), 0)));

	/* No total while a piece may still join it: it would be the size of no download. */
	const still = $derived(checking ? '' : `, ${total} still to download`);

	async function press(): Promise<void> {
		if (busy) return;
		busy = true;
		problem = null;
		try {
			offer = await api.post<Offer>('/performance/models');
			if (offer.job_id) modelsWatch.follow(offer.job_id);
		} catch (error) {
			problem =
				error instanceof ApiError
					? (error.detail ?? error.message)
					: "Sift couldn't start downloading the models. Try again.";
		} finally {
			busy = false;
		}
	}

	/* Put off for good: the same press stays in Settings > Performance. */
	async function later(): Promise<void> {
		if (busy) return;
		busy = true;
		try {
			await saveSettings({ [SUGGEST_KEY]: false });
			if (offer) offer = { ...offer, suggested: false };
		} catch (error) {
			problem =
				error instanceof Error ? error.message : "Sift couldn't save your answer. Try again.";
		} finally {
			busy = false;
		}
	}
</script>

{#if shown && offer}
	{#if placed === 'browse' && phoneWidth.yes}
		<!-- A line over a phone's wall, which the whole offer would fill; the same offer is its sheet. -->
		<div class="line">
			<Button tone="secondary" trailing="chevron_right" full onclick={() => (open = true)}>
				{running ? 'Show the model download' : 'Turn on Faces and Smart Search'}
			</Button>
		</div>
		<Drawer side="bottom" label="Models" bind:open>
			<div class="offer">{@render whole(offer)}</div>
		</Drawer>
	{:else}
		<Panel label="Models">{@render whole(offer)}</Panel>
	{/if}
{/if}

{#snippet whole(offer: Offer)}
	<p class="said">
		{#if placed === 'browse'}
			Faces, Smart Search and Watermarks each need a model, a file that recognizes what's in your
			pictures, which Sift doesn't come with. Download every model together{still}:
		{:else}
			Download every model Sift's features need together{still}:
		{/if}
	</p>
	<ul class="pieces">
		{#each missing as piece (piece.key)}
			<li>
				<strong>{piece.feature}</strong>, {size(piece.download_bytes)} still to download: {piece.purpose}
			</li>
		{/each}
		{#if gpu}
			<li>
				<strong>GPU support</strong> for {gpu.card}, {size(gpu.download_bytes)} still to download: runs
				the models on the GPU instead of the CPU.
			</li>
		{/if}
	</ul>
	{#each missing.filter((one) => one.note) as piece (piece.key)}
		<p class="note">{piece.note}</p>
	{/each}
	<!-- In Settings the GPU block over this says it. -->
	{#if checking && !running && placed === 'browse'}<p class="note">{STILL_CHECKING}</p>{/if}
	{#if offer.gpu && !offer.gpu.available}
		<p class="note">
			GPU support for {offer.gpu.card} isn't available in this version of Sift, so the models run on the
			CPU.
		</p>
	{/if}

	{#if running}
		<ProgressBar value={modelsWatch.fraction * 100} label="Downloading the models" />
		<p class="note">
			{modelsWatch.note ?? modelsWatch.status}. You can leave this screen. The download continues,
			and each feature turns on once its model is downloaded.
		</p>
	{/if}

	<Problem message={problem ?? failed} />

	{#if !running}
		<div class="answers">
			<Hint onlyWhy heading="Download the models" sentence={checking ? STILL_CHECKING : ''}>
				<Button
					tone="primary"
					icon="download"
					disabled={checking || momentary(busy)}
					onclick={() => void press()}
				>
					{failed ? 'Try again' : 'Download the models'}
				</Button>
			</Hint>
			{#if placed === 'browse'}
				<Button disabled={momentary(busy)} onclick={() => void later()}>Not now</Button>
			{/if}
		</div>
	{/if}
{/snippet}

<style>
	.line {
		padding: var(--space-3) var(--page-pad) 0;
	}

	.offer {
		display: grid;
		gap: var(--space-3);
		padding: var(--space-2) var(--page-pad) var(--space-4);
	}

	.said,
	.note {
		margin: 0;
		font: var(--text-body-sm);
		/* A whole pixel, so the panel is too and the wall under it starts on one. A browser
		   without `round()` drops this line and keeps the face's own. */
		line-height: var(--line-whole);
		color: var(--sift-ink-2);
	}

	.pieces {
		margin: 0;
		padding-inline-start: var(--space-4);
		font: var(--text-body-sm);
		line-height: var(--line-whole);
		color: var(--sift-ink-2);
	}

	.answers {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-2);
		/* Clear of the panel's own corner, so each button keeps its own. */
		padding-block-end: var(--space-1);
	}
</style>
