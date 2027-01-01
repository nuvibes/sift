<script lang="ts">
	import { onMount } from 'svelte';

	import BackButton from '$lib/components/common/BackButton.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import DoorCard from '$lib/components/common/DoorCard.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import { bridge, type SetupStep } from '$lib/bridge';
	import { momentary } from '$lib/tips/greyed';

	const inTheApp = bridge.canSetUp();

	let suggested = $state<{ path: string; existing: boolean } | null>(null);
	let pressed = $state<'keep' | 'pick' | 'back' | null>(null);
	let step = $state<SetupStep | null>(null);
	const busy = $derived(pressed !== null);
	let problem = $state<string | null>(null);

	const waiting = $derived(
		pressed === null || pressed === 'back'
			? null
			: step === 'checking'
				? 'Checking the folder.'
				: step === 'starting'
					? suggested?.existing && pressed === 'keep'
						? 'Opening your library. This can take a little while.'
						: 'Setting up Sift in that folder. This can take a little while the first time.'
					: pressed === 'pick'
						? 'Choose a folder in the window that opened.'
						: 'Checking the folder.'
	);

	onMount(() => {
		void (async () => {
			suggested = await bridge.suggestedLibrary();
		})();
		return bridge.onSetupProgress((next) => (step = next));
	});

	async function goBack() {
		if (busy) return;
		pressed = 'back';
		problem = null;
		const settled = await bridge.setupBack();
		if (settled.ok) return;
		problem = settled.refusal;
		pressed = null;
	}

	async function settle(pick: boolean) {
		if (busy) return;
		pressed = pick ? 'pick' : 'keep';
		step = null;
		problem = null;
		const settled = await bridge.chooseLibrary(pick);
		if (settled.ok) return;
		problem = settled.refusal;
		pressed = null;
		step = null;
	}
</script>

<svelte:head>
	<title>Sift</title>
</svelte:head>

{#if inTheApp}
	<DoorCard heading="Sift data">
		<Problem message={problem} />

		<p class="offered">{suggested?.existing ? '(Your existing library)' : '(Default)'}</p>

		<p class="where data">{suggested?.path ?? 'Checking for a library you already have\u2026'}</p>

		{#if suggested?.existing}
			<p class="explain">
				This folder already contains a Sift library. Keep it to continue where you left off, or
				choose a different folder to start a new one.
			</p>
		{:else}
			<p class="explain">
				Choose where Sift stores its database, settings and generated files, such as thumbnails. If
				you already have a library, choose its folder instead.
			</p>
		{/if}

		<Note>This doesn't move or change your photos and videos.</Note>

		<Button
			tone="primary"
			busy={pressed === 'keep'}
			disabled={momentary(busy || suggested === null)}
			onclick={() => void settle(false)}
		>
			{suggested?.existing ? 'Keep this library' : 'Choose this folder'}
		</Button>
		<Button
			tone="ghost"
			busy={pressed === 'pick'}
			disabled={momentary(busy)}
			onclick={() => void settle(true)}
		>
			Choose a different folder
		</Button>
		{#if waiting}
			<p class="explain" role="status">{waiting}</p>
		{/if}
		<BackButton label="How Sift runs" onback={() => void goBack()} />
	</DoorCard>
{:else}
	<DoorCard
		heading="This page is for the Sift app"
		explain="The Sift app uses this page to ask where to store Sift's data."
	>
		<Note>
			You're already using Sift, so you don't need to choose a folder. To see or move Sift's
			folders, search Settings for Sift data.
		</Note>
	</DoorCard>
{/if}

<style>
	.where {
		margin: 0;
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-md);
		background: var(--sift-surface-2);
		color: var(--sift-ink);
		overflow-wrap: anywhere;
	}

	.offered {
		margin: 0;
		font: var(--text-label);
		font-weight: 400;
		color: var(--sift-ink-3);
	}

	.explain {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
