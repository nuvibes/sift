<script lang="ts">
	import { onMount } from 'svelte';
	import ChooseFile from '$lib/components/common/ChooseFile.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import { FirstFewEach } from '$lib/components/common/show-more.svelte';
	import FolderSheet, { type ChosenFolder } from '$lib/library/FolderSheet.svelte';
	import { Grants } from '$lib/library/grants-state.svelte';
	import { api } from '$lib/api/client';
	import {
		READING_THE_FOLDER,
		folderImport,
		importFolderByPath,
		importFolderFromDevice,
		refusalOfImport
	} from '$lib/people/folder-import.svelte';
	import ActionRow from './ActionRow.svelte';

	interface Props {
		id: string;
		label: string;
		help: string;
		more?: string;
		action: string;
		busy: string;
		onstarted?: () => void;
	}

	let { id, label, help, more, action, busy, onstarted }: Props = $props();

	const COPY = {
		title: 'Choose a folder of People',
		pickHelp: 'Choose the folder with a subfolder for each Person.',
		use: 'Import this folder',
		device: 'Import from this device',
		deviceHelp:
			'Import a folder from this device instead of the computer running Sift. This takes longer, because Sift uploads every photo first.',
		sending: 'Uploading the folder to Sift\u2026',
		cancel: 'Cancel import',
		canceling: 'Canceling\u2026',
		bar: 'Importing a folder of People',
		leave:
			'The import continues if you leave this page. You can follow or cancel it in Activity. If you cancel it, Sift keeps the faces it already imported.'
	} as const;

	const grants = new Grants();

	let open = $state(false);
	let sheet = $state<FolderSheet>();
	const fileSteps = new FirstFewEach();
	let sending = $state<'path' | 'upload' | null>(null);
	let reading = $state(false);
	let stopping = $state(false);
	let problem = $state<string | null>(null);

	onMount(() => {
		void folderImport.resume();
	});

	async function start(kind: 'path' | 'upload', send: () => Promise<string>): Promise<void> {
		sending = kind;
		problem = null;
		folderImport.outcome = null;
		try {
			folderImport.follow(await send());
			onstarted?.();
		} catch (error) {
			problem = refusalOfImport(error);
		} finally {
			sending = null;
		}
	}

	async function press(): Promise<void> {
		problem = null;
		if (folderImport.running) {
			await cancel();
			return;
		}
		await sheet?.show();
	}

	async function useChosen({ path, outside }: ChosenFolder): Promise<void> {
		if (outside) await grants.ensure(path);
		void start('path', () => importFolderByPath(path));
	}

	// quirk: A browser fires no event while it lists the files of a chosen folder
	function armReading(): void {
		const settle = () => {
			window.removeEventListener('focus', onFocus);
			window.removeEventListener('cancel', onCancel, true);
		};
		const onFocus = () => {
			reading = true;
			settle();
		};
		const onCancel = () => {
			reading = false;
			settle();
		};
		window.addEventListener('focus', onFocus);
		window.addEventListener('cancel', onCancel, true);
	}

	function fromDevice(files: File[]): void {
		reading = false;
		open = false;
		void start('upload', () => importFolderFromDevice(files));
	}

	async function cancel(): Promise<void> {
		const jobId = folderImport.jobId;
		if (!jobId || stopping) return;
		stopping = true;
		try {
			await api.post(`/jobs/${jobId}/cancel`);
		} catch {
			problem = "Sift couldn't cancel the import. Cancel it in Activity.";
		} finally {
			stopping = false;
		}
	}

	const pressSays = $derived(
		folderImport.running
			? stopping
				? COPY.canceling
				: COPY.cancel
			: sending !== null || reading
				? busy
				: action
	);
</script>

<ActionRow
	{id}
	{label}
	{help}
	action={pressSays}
	icon={folderImport.running ? undefined : 'upload'}
	busy={sending !== null || reading || stopping}
	disclosure={more}
	onclick={() => void press()}
>
	{#if reading}
		<p class="status" role="status">{READING_THE_FOLDER}</p>
	{:else if sending === 'upload'}
		<p class="status" role="status">{COPY.sending}</p>
	{:else if folderImport.running}
		{#if !folderImport.waiting}
			<ProgressBar value={folderImport.fraction * 100} label={COPY.bar} />
		{/if}
		<p class="status" role="status">{folderImport.status}</p>
		<p class="small">{COPY.leave}</p>
	{:else if folderImport.outcome}
		<p class="status" class:ready={folderImport.succeeded}>{folderImport.outcome}</p>
		{#each folderImport.folds as fold (fold.summary)}
			{@const steps = fileSteps.of(fold.summary, () => fold.files.length)}
			<div class="files">
				<p class="summary">{fold.summary}</p>
				<ul>
					{#each fold.files.slice(0, steps.shown) as file (file)}
						<li>{file}</li>
					{/each}
				</ul>
				<ShowMore of={steps} />
			</div>
		{/each}
	{/if}
	<Problem message={problem} />
</ActionRow>

<FolderSheet
	bind:this={sheet}
	bind:open
	title={COPY.title}
	help={COPY.pickHelp}
	use={COPY.use}
	icon="upload"
	onchoose={useChosen}
>
	{#if reading}
		<p class="help" role="status">{READING_THE_FOLDER}</p>
	{/if}
	<div class="device">
		<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
		<span onclickcapture={armReading}>
			<ChooseFile
				directory
				label={COPY.device}
				icon="upload"
				busy={reading}
				onchooseAll={fromDevice}
			>
				{COPY.device}
			</ChooseFile>
		</span>
		<p class="help">{COPY.deviceHelp}</p>
	</div>
</FolderSheet>

<style>
	.small {
		margin: 0;
		font: var(--text-body-sm);
	}

	.status {
		margin: 0;
		color: var(--sift-ink-3);
	}

	.status.ready {
		color: var(--sift-ink);
	}

	.files {
		margin-block-start: var(--space-3);
	}

	.summary {
		margin: 0 0 var(--space-1);
		color: var(--sift-ink-2);
	}

	.files ul {
		margin: 0;
		padding: 0;
		padding-inline-start: var(--space-3);
		list-style: none;
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		font: var(--text-body-sm);
	}

	.device {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: var(--space-2);
	}

	.help {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
