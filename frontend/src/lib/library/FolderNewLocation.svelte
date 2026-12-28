<script lang="ts" module>
	export const NEW_LOCATION_COPY = {
		title: 'Move folder',
		lede: (name: string) =>
			`Move ${name} to another drive or NAS, such as when this drive is full, and keep its People, tags and History. Sift moves the files for you, and the folder becomes a library folder of its own.`,
		place: 'New location',
		help: "Choose an empty folder that isn't inside any of your library folders.",
		choose: 'Choose\u2026',
		notChosen: 'Not chosen yet',
		pick: "Press folders until you're in the empty folder you want.",
		use: 'Use this folder',
		go: 'Move folder',
		cancel: 'Cancel',
		more:
			"The folder keeps who it's shared with, its import settings and its rule, and each file keeps " +
			'its People, tags and History. Sift has no Undo for this move.',
		started:
			'Moving the folder to the new location. You can follow the move in Settings > Tasks and Activity.',
		failed: "Sift couldn't start moving the folder. Try again."
	};
</script>

<script lang="ts">
	/* Move folder, for a folder inside a library folder: it becomes a library folder of its
	   own at the new location, its files moved there by a task. Nothing else about it changes. */
	import { Button, Field, Problem, Hint } from '$lib/components/common';
	import Modal from '$lib/components/common/Modal.svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import { api, ApiError } from '$lib/api/client';
	import PathText from '$lib/components/PathText.svelte';
	import FolderSheet from './FolderSheet.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { GREYED } from '$lib/tips/greyed';

	interface Props {
		open?: boolean;
		/** The folder that moves. */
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

	let sheet = $state<FolderSheet>();
	let choosing = $state(false);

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
			<Field label={NEW_LOCATION_COPY.place} help={NEW_LOCATION_COPY.help}>
				{#snippet control({ id, describedBy })}
					<div class="with-choice">
						<span class="chosen">
							{#if place}<PathText path={place} />{:else}{NEW_LOCATION_COPY.notChosen}{/if}
						</span>
						<Button
							{id}
							aria-label={`${NEW_LOCATION_COPY.choose} ${NEW_LOCATION_COPY.place}`}
							aria-describedby={describedBy}
							icon="folder"
							onclick={() => void sheet?.show()}
						>
							{NEW_LOCATION_COPY.choose}
						</Button>
					</div>
				{/snippet}
			</Field>
			{#if refusal}
				<Problem message={refusal} />
			{/if}
			<MoreAbout text={NEW_LOCATION_COPY.more} />
			<div class="buttons">
				<Cancel type="button" class="cancel">{NEW_LOCATION_COPY.cancel}</Cancel>
				<Hint onlyWhy heading={NEW_LOCATION_COPY.go} sentence={place.trim() ? '' : GREYED.noFolder}>
					<Button type="submit" disabled={busy || !place.trim()}>
						{NEW_LOCATION_COPY.go}
					</Button>
				</Hint>
			</div>
		</form>
	{/snippet}
</Modal>

<!-- An empty folder outside every library folder is usually elsewhere, so the drives come first. -->
<FolderSheet
	bind:this={sheet}
	bind:open={choosing}
	scope="machine"
	title={NEW_LOCATION_COPY.place}
	help={NEW_LOCATION_COPY.pick}
	use={NEW_LOCATION_COPY.use}
	onchoose={({ path }) => {
		place = path;
	}}
/>

<style>
	.place {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}
	.with-choice {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}
	/* The place, as long as it is, cut rather than widening the sheet. */
	.chosen {
		flex: 1;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font: var(--text-body);
		color: var(--sift-ink-2);
	}
</style>
