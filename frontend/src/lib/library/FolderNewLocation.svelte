<script lang="ts" module>
	export const NEW_LOCATION_COPY = {
		title: 'Change location',
		lede: (name: string) =>
			`${name} becomes a library folder of its own at the new place, and its files move there.`,
		place: 'New place',
		help: 'An empty folder outside every library folder.',
		choose: 'Choose\u2026',
		notChosen: 'Not chosen yet',
		pick: 'Click an empty folder, or open one to choose a folder inside.',
		use: 'Use this folder',
		go: 'Change location',
		cancel: 'Cancel',
		more:
			"Who it's shared with, its import answers and its rule go with it, and each file keeps its " +
			'People, tags and History. To undo, change its location back.',
		started: 'Moving files \u2014 progress is on Tasks.',
		failed: "Sift couldn't start that. Try again."
	};
</script>

<script lang="ts">
	/* Change location for a folder inside a library folder: it becomes a library folder of its
	   own at the new place, its files moved there by a task. Nothing else about it changes. */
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
