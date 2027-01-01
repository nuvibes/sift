<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import { page } from '$app/state';
	import { isMissing } from '$lib/api/client';
	import { openAsset } from '$lib/player/asset-view';
	import { thumbUrl } from '$lib/entity/art';
	import { SvelteSet } from 'svelte/reactivity';
	import { whenNear } from '$lib/grid/near';
	import { picture } from '$lib/grid/pictures.svelte';

	const near = new SvelteSet<string>();
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SettingLink from '$lib/components/common/SettingLink.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import DeleteDialog, { type DeleteMode } from '$lib/components/DeleteDialog.svelte';
	import { AssetActions, type Actionable } from '$lib/grid/actions.svelte';
	import { session } from '$lib/shell/session.svelte';
	import OrganizeHeader from '$lib/components/organize/OrganizeHeader.svelte';
	import PathText from '$lib/components/PathText.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import { organizeCrumbs } from '$lib/organize/bands';
	import { heldBoard } from '$lib/organize/organize.svelte';
	import {
		describeCloseness,
		fetchGroup,
		formatBytes,
		formatDimensions,
		formatDuration,
		type Group,
		type GroupFile
	} from '$lib/settings-ui/maintenance-state.svelte';
	import { GREYED } from '$lib/tips/greyed';

	const key = $derived(page.params.id ?? '');
	const method = $derived(key.split(':')[0] ?? '');
	const first = $derived(key.split(':')[1] ?? '');

	let group = $state<Group | null>(null);
	let loading = $state(true);
	let missing = $state(false);
	let failed = $state(false);
	let failure: unknown = $state(null);

	let asked = 0;

	async function load() {
		if (!method || !first) return;
		const ask = (asked += 1);
		loading = true;
		failed = false;
		missing = false;
		try {
			const found = await fetchGroup(method, first);
			if (ask === asked) group = found;
		} catch (error) {
			if (ask !== asked) return;
			missing = isMissing(error);
			[failed, failure] = [!missing, error];
			group = null;
		} finally {
			if (ask === asked) loading = false;
		}
	}

	$effect(() => {
		void key;
		group = null;
		void load();
	});

	function nameOf(file: GroupFile): string {
		return file.original_filename || `the file with the ID ending ${file.id.slice(-6)}`;
	}

	function look(chain: Group, file: GroupFile) {
		openAsset(
			file.id,
			chain.files.map((one) => ({ id: one.id, runs: one.media_type !== 'image' }))
		);
	}

	const title = $derived(
		group ? `${counted(group.files.length)} files chained together` : 'A chain of similar files'
	);

	const actions = new AssetActions<Actionable>({
		lookup: (id) => {
			const held = group?.files.find((one) => one.id === id);
			return held && { ...held, favorite: false, rating: null };
		},
		selection: new Selection(),
		refresh: () => void load()
	});
	let deleteOpen = $state(false);
	let deleting = $state<string[]>([]);
	let deletingName = $state<string | null>(null);

	function keepOnly(chain: Group, file: GroupFile) {
		const going = chain.files.filter((one) => one.id !== file.id && !one.concealed);
		deleting = going.map((one) => one.id);
		deletingName = going.length === 1 ? going[0].original_filename : null;
		deleteOpen = deleting.length > 0;
	}
</script>

<svelte:head><title>A chain of similar files</title></svelte:head>

<PageFrame crumbs={organizeCrumbs(heldBoard.found?.queues ?? [], 'duplicates', title)}>
	{#snippet header()}
		<OrganizeHeader queue="duplicates" here={title}></OrganizeHeader>
	{/snippet}

	{#if loading && group === null}
		<PanelLoading of="faces" />
	{:else if missing}
		<Empty scope="page" icon="content_copy" title="This chain doesn't exist anymore">
			You already decided this in another window, or the How similar duplicates must be setting
			changed. Any files left to review are in Duplicates.
		</Empty>
	{:else if failed}
		<Problem {failure} message="Sift couldn't load that chain. Try again in a moment." />
	{:else if group}
		{@const chain = group}
		<p class="closeness">{describeCloseness(chain)}</p>
		<ul class="files">
			{#each chain.files as file (file.id)}
				<li class="file">
					<Hint
						onlyWhy
						heading={nameOf(file)}
						sentence={file.concealed ? GREYED.fileHidden : ''}
						stretch
						shrinks
					>
						<Pressable
							class="preview"
							feedback="none"
							radius="sm"
							onclick={() => look(chain, file)}
							disabled={file.concealed}
							aria-label="Open {nameOf(file)}"
						>
							<img
								{@attach picture(() => (near.has(file.id) ? thumbUrl(file) : undefined))}
								alt=""
								decoding="async"
								{@attach whenNear(() => near.add(file.id))}
							/>
						</Pressable>
					</Hint>
					{#if file.concealed}
						<p class="unknown">Hidden. Unlock Hidden to see this file.</p>
					{:else}
						<p class="name">{nameOf(file)}</p>
						{#if file.where}
							<p class="where"><PathText path={file.where} /></p>
						{/if}
						<p class="facts">
							{formatBytes(file.size_bytes)}{formatDimensions(file.width, file.height)
								? ` \u00b7 ${formatDimensions(file.width, file.height)}`
								: ''}{file.duration_ms ? ` \u00b7 ${formatDuration(file.duration_ms)}` : ''}
						</p>
						{#if session.isAdmin && chain.files.length > 1}
							<Button
								tone="ghost"
								icon="check_circle"
								aria-label="Keep {nameOf(file)} and delete the other {chain.files.length - 1}"
								onclick={() => keepOnly(chain, file)}
							>
								Keep this one
							</Button>
						{/if}
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
</PageFrame>

<DeleteDialog
	bind:open={deleteOpen}
	count={deleting.length}
	name={deletingName}
	ids={deleting}
	canDeleteFromDisk={session.isAdmin}
	unavailableReason="Only admins can delete files from disk."
	onconfirm={(mode: DeleteMode) => void actions.remove(deleting, mode)}
/>

<style>
	.closeness {
		margin: 0 0 var(--space-3);
		color: var(--sift-ink-3);
		font: var(--text-body);
	}

	.files {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(min(140px, 100%), 1fr));
		gap: var(--space-3);
	}

	.file {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.file :global(.preview) {
		inline-size: 100%;
	}

	.file :global(.preview img) {
		outline: 2px solid transparent;
		outline-offset: 2px;
		transition: outline-color var(--dur-instant) var(--ease);
	}

	.file :global(.preview:hover:not(:disabled) img) {
		outline: 2px solid var(--sift-line-strong);
		outline-offset: 2px;
	}

	.file img {
		display: block;
		inline-size: 100%;
		aspect-ratio: 1 / 1;
		object-fit: contain;
		background: var(--sift-surface-3);
		border-radius: var(--radius-sm);
	}

	.name,
	.where,
	.facts,
	.unknown {
		margin: 0;
		overflow-wrap: anywhere;
	}

	.name {
		font: var(--text-body-sm);
		color: var(--sift-ink);
	}

	.where {
		font: var(--text-micro);
		color: var(--sift-ink-3);
	}

	.facts {
		font: var(--text-micro);
		color: var(--sift-ink-2);
		font-variant-numeric: tabular-nums;
	}

	.unknown {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
