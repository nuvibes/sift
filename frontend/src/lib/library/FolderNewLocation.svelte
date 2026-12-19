<script lang="ts" module>
	export const NEW_LOCATION_COPY = {
		title: 'Change location',
		lede: (name: string) =>
			`${name} becomes a library folder of its own at the new place, and its files move there.`,
		place: 'New place',
		help: 'An empty folder outside every library folder.',
		choose: 'Choose\u2026',
		go: 'Change location',
		cancel: 'Cancel',
		more:
			"Who it's shared with, its import answers and its rule go with it; each file keeps its " +
			'People, tags and History. To undo, change its location back.',
		started: 'Moving files \u2014 progress is on Tasks.',
		failed: "Sift couldn't start that. Try again."
	};
</script>

<script lang="ts">
	/* Change location for a folder inside a library folder: it becomes a library folder of its
	   own at the new place, its files moved there by a task. Nothing else about it changes. */
	import { Button, Field, Problem, TextInput } from '$lib/components/common';
	import Modal from '$lib/components/common/Modal.svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import { api, ApiError } from '$lib/api/client';
	import { bridge } from '$lib/bridge';
	import { toasts } from '$lib/shell/toasts.svelte';

	interface Props {
		open?: boolean;
		/** The folder whose location changes. */
		folder: { id: string; name: string } | null;
		/** Told once the task is queued. */
		onstarted?: () => void;
	}

	let { open = $bindable(false), folder, onstarted }: Props = $props();

	let place = $state('');
	let refusal = $state<string | null>(null);
	let busy = $state(false);

	$effect(() => {
		if (open) {
			place = '';
			refusal = null;
		}
	});

	async function choose() {
		const chosen = await bridge.chooseFolder();
		if (chosen !== null) place = chosen;
	}

	async function go() {
		if (folder === null || !place.trim()) return;
		busy = true;
		refusal = null;
		try {
			await api.post(`/organize/folders/${encodeURIComponent(folder.id)}/change-location`, {
				body: { target: place.trim() }
			});
			open = false;
			toasts.show(NEW_LOCATION_COPY.started);
			onstarted?.();
		} catch (error) {
			refusal =
				error instanceof ApiError ? (error.detail ?? error.message) : NEW_LOCATION_COPY.failed;
		} finally {
			busy = false;
		}
	}
</script>

<Modal
	bind:open
	title={NEW_LOCATION_COPY.title}
	description={folder ? NEW_LOCATION_COPY.lede(folder.name) : ''}
	sheetClass="folder-new-location"
>
	{#snippet children({ Cancel })}
		<form
			class="place"
			onsubmit={(event) => {
				event.preventDefault();
				void go();
			}}
		>
			<div class="with-choice">
				<Field label={NEW_LOCATION_COPY.place} help={NEW_LOCATION_COPY.help}>
					{#snippet control({ id, describedBy })}
						<TextInput {id} bind:value={place} {describedBy} autocomplete="off" />
					{/snippet}
				</Field>
				{#if bridge.canChooseFolder()}
					<Button size="small" icon="folder" onclick={() => void choose()}>
						{NEW_LOCATION_COPY.choose}
					</Button>
				{/if}
			</div>
			{#if refusal}
				<Problem message={refusal} />
			{/if}
			<MoreAbout text={NEW_LOCATION_COPY.more} />
			<div class="buttons">
				<Cancel type="button" class="cancel">{NEW_LOCATION_COPY.cancel}</Cancel>
				<Button type="submit" disabled={busy || !place.trim()}>
					{NEW_LOCATION_COPY.go}
				</Button>
			</div>
		</form>
	{/snippet}
</Modal>

<style>
	.place {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}
	.with-choice {
		display: flex;
		align-items: flex-end;
		gap: var(--space-2);
	}
	.with-choice > :global(:first-child) {
		flex: 1;
	}
</style>
