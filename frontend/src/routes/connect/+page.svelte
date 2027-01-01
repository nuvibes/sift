<script lang="ts">
	import { onMount } from 'svelte';

	import { bridge } from '$lib/bridge';
	import { bridge as shell, type SavedServer } from '$lib/bridge';
	import BackButton from '$lib/components/common/BackButton.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import DoorCard from '$lib/components/common/DoorCard.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { momentary } from '$lib/tips/greyed';

	let address = $state('');
	let error = $state<string | null>(null);
	let busy = $state(false);

	const inTheApp = bridge.canSaveServer();
	const canGoBack = bridge.canSetUp();

	let servers = $state<SavedServer[]>([]);

	onMount(() => {
		void (async () => {
			const state = await shell.connectState();
			address = state.last ?? '';
			servers = state.servers;
			if (state.problem) error = state.problem;
		})();
	});

	function use(one: SavedServer) {
		address = one.origin;
		error = null;
	}

	async function forget(one: SavedServer) {
		servers = await shell.forgetServer(one.origin);
		if (address === one.origin) address = '';
	}

	async function goBack() {
		if (busy) return;
		busy = true;
		error = null;
		const settled = await bridge.setupBack();
		if (settled.ok) return;
		error = settled.refusal;
		busy = false;
	}

	async function connect(event: SubmitEvent) {
		event.preventDefault();
		const typed = address.trim();
		if (!typed) return;
		busy = true;
		error = null;
		try {
			const refusal = await bridge.saveServer(typed);
			if (refusal !== null) error = refusal;
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head>
	<title>Sift</title>
</svelte:head>

{#if inTheApp}
	<DoorCard
		heading="Which computer is your library on?"
		explain="Enter the address of the computer running Sift, such as http://192.168.1.20:5171."
		onsubmit={connect}
	>
		<Field label="Address">
			{#snippet control({ id, describedBy })}
				<TextInput
					{id}
					type="text"
					inputmode="url"
					placeholder="http://192.168.1.20:5171"
					{describedBy}
					autocapitalize="none"
					spellcheck="false"
					bind:value={address}
				/>
			{/snippet}
		</Field>

		<Problem message={error} />

		<Button tone="primary" type="submit" disabled={momentary(busy)}>
			{busy ? 'Connecting\u2026' : 'Connect'}
		</Button>

		{#if servers.length > 0}
			<ul class="saved" aria-label="Saved addresses">
				{#each servers as one (one.origin)}
					<li>
						<Button tone="ghost" onclick={() => use(one)}>{one.label}</Button>
						<Tooltip label="Remove {one.label}">
							<Button
								tone="ghost"
								icon="close"
								aria-label="Remove {one.label}"
								onclick={() => void forget(one)}
							/>
						</Tooltip>
					</li>
				{/each}
			</ul>
		{/if}

		{#if canGoBack}
			<BackButton label="How Sift runs" onback={() => void goBack()} />
		{/if}

		<p class="quiet">
			This device only stores the address. Your library stays on the computer running Sift.
		</p>
		<p class="quiet">
			You can do everything from here that you can on the computer running Sift, except for Windows
			permission prompts. You need to answer those there.
		</p>
	</DoorCard>
{:else}
	<DoorCard
		heading="This page is for the Sift app"
		explain="The Sift app uses this page to ask where your library is."
	>
		<Note>
			You're already using Sift, so you don't need to enter an address. To open a different library,
			use the Sift app.
		</Note>
	</DoorCard>
{/if}

<style>
	.saved {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.saved li {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-2);
	}
</style>
