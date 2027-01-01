<script lang="ts">
	/* LIVE: nothing moves it (only its own download changes it, and it is read again when that ends) */
	import { onMount, untrack } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import Button from '$lib/components/common/Button.svelte';
	import Drawer from '$lib/components/common/Drawer.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { askAgainWhile } from '$lib/settings-ui/ask-again.svelte';
	import { STILL_CHECKING } from '$lib/settings-ui/still-checking';
	import { saveSettings } from '$lib/settings-ui/settings';
	import { session } from '$lib/shell/session.svelte';
	import { size } from '$lib/library/facts';
	import { modelsWatch } from '$lib/jobs/models-all.svelte';
	import type { ModelsOfferView as Offer } from './models-offer';
	import { momentary } from '$lib/tips/greyed';

	const SUGGEST_KEY = 'performance.suggest_models';

	let {
		placed,
		fresh = true,
		settled = $bindable(false)
	}: {
		placed: 'browse' | 'settings';
		fresh?: boolean;
		settled?: boolean;
	} = $props();

	let offer = $state<Offer | null>(null);
	let asked = $state(false);
	let busy = $state(false);
	let problem = $state<string | null>(null);
	let open = $state(false);

	async function read(): Promise<void> {
		if (!session.isAdmin) {
			asked = true;
			return;
		}
		try {
			offer = await api.get<Offer>('/performance/models');
		} catch {
			offer = null;
		} finally {
			asked = true;
		}
	}

	const wanted = $derived(placed === 'settings' || fresh || modelsWatch.running);

	$effect(() => {
		void modelsWatch.outcome;
		if (wanted) untrack(() => void read());
		else asked = true;
	});

	onMount(() => {
		if (session.isAdmin) void modelsWatch.resume();
	});

	const checking = $derived(offer?.device_checking === true);
	askAgainWhile(
		() => checking && shown && !busy,
		async () => {
			const drawn = offer;
			const read = await api.get<Offer>('/performance/models');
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

	function asSaid(bytes: number): number {
		const unit = 1000 ** Math.floor(Math.log10(Math.max(1, bytes)) / 3);
		const step = bytes / unit < 10 ? unit / 10 : unit;
		return Math.round(bytes / step) * step;
	}

	const lines = $derived([
		...missing.map((one) => one.download_bytes),
		...(gpu ? [gpu.download_bytes] : [])
	]);
	const total = $derived(size(lines.reduce((sum, bytes) => sum + asSaid(bytes), 0)));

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
			Facial recognition, Smart Search and watermark recognition each need an AI model, which
			doesn't come with Sift. Download all of them{still}:
		{:else}
			Download the models for facial recognition, Smart Search and watermark recognition{still}:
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
				<strong>GPU support</strong> for {gpu.card}, {size(gpu.download_bytes)} still to download. This
				lets the models use your GPU instead of the CPU.
			</li>
		{/if}
	</ul>
	{#each missing.filter((one) => one.note) as piece (piece.key)}
		<p class="note">{piece.note}</p>
	{/each}
	{#if checking && !running && placed === 'browse'}<p class="note">{STILL_CHECKING}</p>{/if}
	{#if offer.gpu && !offer.gpu.available}
		<p class="note">
			GPU support for {offer.gpu.card} isn't available in this version of Sift, so the models use the
			CPU.
		</p>
	{/if}

	{#if running}
		<ProgressBar value={modelsWatch.fraction * 100} label="Downloading the models" />
		<p class="note">
			{modelsWatch.note ?? modelsWatch.status}. You can leave this page. Each feature turns on when
			its model is ready.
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
		padding-block-end: var(--space-1);
	}
</style>
