<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import PanelBar from '$lib/components/organize/PanelBar.svelte';
	import ExtraCopiesBar from '$lib/components/organize/ExtraCopiesBar.svelte';
	import { page as address } from '$app/state';
	import { revealAnchored } from '$lib/organize/anchor';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing, type ToastWords } from '$lib/components/common/toast-pieces';
	import type { OnPaging } from '$lib/components/common/Pager.svelte';
	import { onDestroy, untrack } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import PathText from '$lib/components/PathText.svelte';
	import FileName from '$lib/components/organize/FileName.svelte';
	import { openAsset } from '$lib/player/asset-view';
	import Thumb from '$lib/components/organize/Thumb.svelte';
	import NotDeletedList from '$lib/components/organize/NotDeletedList.svelte';
	import { NotDeleted } from '$lib/organize/not-deleted.svelte';

	import { anchorIn, rememberAnchor } from '$lib/grid/anchor';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import { answered } from '$lib/organize/organize.svelte';
	import {
		Maintenance,
		formatBytes,
		formatDimensions,
		formatDuration,
		type Copy,
		type Redundancy
	} from '$lib/settings-ui/maintenance-state.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { GREYED, momentary } from '$lib/tips/greyed';

	const view = new Maintenance();

	let problem = $state<string | undefined>(undefined);
	const stayed = new NotDeleted();
	let releasing = $state<{ asset: Redundancy; copy: Copy } | null>(null);
	let releaseOpen = $state(false);

	const PAGE = 24;
	const paging = new CardPaging(PAGE);
	const path = address.url.pathname;
	let arriving = true;

	let { onpaging }: { onpaging?: OnPaging } = $props();
	$effect(() => {
		onpaging?.(paging.asPager(view.redundancies.length, view.totalRedundant, 'files'));
	});
	onDestroy(() => onpaging?.(null));

	async function load(): Promise<void> {
		if (!(await view.fillReclaim(paging))) return;
		rememberAnchor(address.url, path, view.redundancies[0]?.asset_id, paging.offset);
	}

	$effect(() => {
		void paging.offset;
		void paging.size;
		if (arriving) {
			arriving = false;
			paging.arrive(untrack(() => anchorIn(address.url)));
		}
		untrack(() => void load());
	});
	whenChanged(libraryChanges, () => void load());

	let revealed = '';

	$effect(() => {
		const wanted = address.url.hash.slice(1);
		if (!wanted || wanted === revealed || view.redundancies.length === 0) return;
		if (revealAnchored(wanted)) revealed = wanted;
	});

	function nameOf(assetId: string): string {
		return `the file with the ID ending ${assetId.slice(-6)}`;
	}

	function askToRelease(asset: Redundancy, copy: Copy) {
		releasing = { asset, copy };
		releaseOpen = true;
	}

	function releasedSaid(asset: Redundancy, copy: Copy): ToastWords {
		const others = asset.copies.filter((one) => one.location_id !== copy.location_id);
		const gone = `Deleted ${copy.path ?? copy.filename} from your disk. `;
		const file = (text: string) => thing('asset', asset.asset_id, text);
		return others.length === 1
			? [gone, 'You still have the copy at ', file(others[0].path ?? others[0].filename), '.']
			: [gone, file(others[0].filename), ` still has ${counted(others.length)} other copies.`];
	}

	async function doRelease() {
		if (!releasing) return;
		const { asset, copy } = releasing;
		stayed.forget();
		problem = await view.release(asset.asset_id, copy.location_id);
		if (problem === undefined) {
			toasts.show(releasedSaid(asset, copy), { tone: 'success' });
			await load();
		}
		answered.changed();
	}

	const releaseFrees = $derived(releasing ? formatBytes(releasing.copy.size_bytes) : '');

	let pageOpen = $state(false);
	const pageGoing = $derived(
		view.redundancies.flatMap((asset) => {
			const keeper = view.copyKeeperOf(asset);
			return asset.copies
				.filter((copy) => copy.location_id !== keeper)
				.map((copy) => ({ asset_id: asset.asset_id, location_id: copy.location_id, copy }));
		})
	);
	const pageFrees = $derived(
		formatBytes(pageGoing.reduce((sum, one) => sum + (one.copy.size_bytes ?? 0), 0))
	);
	const pageConsequence = $derived(
		`For ${counted(view.redundancies.length)} ${view.redundancies.length === 1 ? 'file' : 'files'}, Sift keeps the marked copy and permanently deletes the other ${pageGoing.length} from your disk. This frees up ${pageFrees}. Each file keeps its Tags and rating.`
	);

	function copiesSaid(count: number): string {
		return `${counted(count)} ${count === 1 ? 'copy' : 'copies'}`;
	}

	async function releasePage() {
		const going = pageGoing;
		stayed.forget();
		const done = await view.releaseMany(
			going.map(({ asset_id, location_id }) => ({ asset_id, location_id }))
		);
		if (typeof done === 'string') {
			problem = done;
			return;
		}
		await load();
		problem = undefined;
		const kept = new Set(done.refused_copies.map((one) => one.location_id));
		stayed.keep(
			going
				.filter((one) => kept.has(one.location_id))
				.map(({ asset_id, copy }) => ({ id: asset_id, name: copy.path ?? copy.filename }))
		);
		if (done.released > 0) toasts.show(`${copiesSaid(done.released)} deleted`, { tone: 'success' });
	}

	function shapeOf(asset: Redundancy): string {
		const going = asset.copies.length - 1;
		return `${counted(asset.copies.length)} copies, ${counted(going)} would be deleted, frees ${formatBytes(asset.reclaimable_bytes)}`;
	}

	const standing = $derived.by(() => {
		if (!view.loaded) return '';
		const files = view.totalRedundant === 1 ? 'file' : 'files';
		const shown = '';
		const hidden = view.concealed > 0 ? ' Some of these files are hidden.' : '';
		return `${formatBytes(view.totalReclaimable)} could be freed up by deleting extra copies of ${counted(view.totalRedundant)} ${files}.${shown}${hidden}`;
	});
</script>

<section>
	<Problem
		failure={problem === undefined ? view.failure : null}
		message={problem ?? view.rereadProblem}
	/>
	<NotDeletedList files={stayed.files} noun="copies" />
	<ExtraCopiesBar />

	{#if view.loading && !view.loaded}
		<PanelLoading of="groups" />
	{:else if !view.loaded}
		<Problem
			failure={view.failure}
			message="Sift couldn't load exact duplicates. Reload the page to try again."
		/>
	{:else if view.totalRedundant === 0}
		<Empty scope="page" icon="file_copy" title="No exact duplicates">
			You don't have identical files in more than one location.
		</Empty>
	{:else}
		<PanelBar>
			<p class="total">{standing}</p>
			<Hint
				onlyWhy
				heading="Extra copies on this page"
				sentence={pageGoing.length > 0 ? '' : GREYED.noExtraCopies}
			>
				<Button
					tone="primary"
					icon="delete"
					disabled={view.busy || pageGoing.length === 0}
					onclick={() => (pageOpen = true)}
				>
					Delete the {pageGoing.length} extra {pageGoing.length === 1 ? 'copy' : 'copies'} on this page
				</Button>
			</Hint>
		</PanelBar>

		<ul class="groups">
			{#each view.redundancies as asset (asset.asset_id)}
				{@const keeper = view.copyKeeperOf(asset)}
				<li class="group" id="copy-{asset.asset_id}">
					<Panel tone="recessed" corner="md" inset="lg">
						<div class="inside">
							<header>
								<Chip>Identical</Chip>
								<span class="shape data">{shapeOf(asset)}</span>
							</header>

							<div class="files">
								{#each asset.copies as copy (copy.location_id)}
									<div class="file" class:keeping={copy.location_id === keeper}>
										<Pressable
											class="preview"
											feedback="none"
											radius="sm"
											onclick={() => openAsset(asset.asset_id, [])}
											aria-label="Open {copy.filename}"
										>
											<Thumb kind="asset" id={asset.asset_id} art={asset.art} fit="whole" />
										</Pressable>

										<p class="name"><FileName name={copy.filename} /></p>
										<p class="where"><PathText path={copy.path ?? copy.filename} /></p>
										<p class="facts data">
											{formatBytes(copy.size_bytes)}{formatDimensions(asset.width, asset.height)
												? ` \u00b7 ${formatDimensions(asset.width, asset.height)}`
												: ''}{asset.duration_ms
												? ` \u00b7 ${formatDuration(asset.duration_ms)}`
												: ''}
										</p>

										{#if copy.location_id === keeper}
											<p class="kept"><Icon name="check_circle" /> Keeping this copy</p>
										{:else}
											<div class="acts">
												<Button
													tone="ghost"
													disabled={momentary(view.busy)}
													aria-label="Keep {copy.filename} instead"
													onclick={() => view.chooseCopy(asset, copy.location_id)}
												>
													Keep this one instead
												</Button>
												<Hint
													onlyWhy
													heading="Delete this copy"
													sentence={asset.copies.length > 1 ? '' : GREYED.onlyCopy}
												>
													<Button
														tone="ghost"
														icon="delete"
														onclick={() => askToRelease(asset, copy)}
														disabled={view.busy || asset.copies.length < 2}
													>
														Delete this copy
													</Button>
												</Hint>
											</div>
										{/if}
									</div>
								{/each}
							</div>
						</div>
					</Panel>
				</li>
			{/each}
		</ul>
	{/if}
</section>

<ConfirmDialog
	bind:open={pageOpen}
	title="Delete every extra copy on this page?"
	consequence={pageConsequence}
	confirmLabel="Delete {counted(pageGoing.length)} {pageGoing.length === 1 ? 'copy' : 'copies'}"
	destructive
	onconfirm={() => void releasePage()}
/>

<ConfirmDialog
	bind:open={releaseOpen}
	title="Delete this copy?"
	consequence={releasing
		? `This permanently deletes ${releasing.copy.path ?? releasing.copy.filename} from your disk and frees up ${releaseFrees}. You still have the file in its other ${releasing.asset.copies.length - 1 === 1 ? 'location' : 'locations'}, with its Tags and rating.`
		: ''}
	confirmLabel="Delete copy"
	destructive
	onconfirm={doRelease}
/>

<style>
	section {
		position: relative;
	}

	.total {
		flex: 1 1 24ch;
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body);
	}

	.data {
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}

	.groups {
		list-style: none;
		margin: 0 0 var(--space-4);
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	.inside {
		min-inline-size: 0;
	}

	.group header {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		flex-wrap: wrap;
		margin-block-end: var(--space-4);
	}

	.shape {
		color: var(--sift-ink-3);
		font: var(--text-micro);
	}

	.files {
		display: grid;
		--card: 300px;
		grid-template-columns: repeat(auto-fit, minmax(min(200px, 100%), var(--card)));
		justify-content: start;
		gap: var(--space-4);
	}

	.file {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	.acts,
	.kept {
		margin-block-start: auto;
	}

	.acts {
		display: flex;
		flex-wrap: wrap;
		justify-content: flex-end;
		gap: var(--space-2);
	}

	.keeping {
		outline: 2px solid var(--sift-accent);
		outline-offset: var(--space-2);
		border-radius: var(--radius-sm);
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

	.file :global(.preview img) {
		max-block-size: var(--card);
	}

	.name,
	.where,
	.facts,
	.kept {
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
	}

	.kept {
		display: flex;
		align-items: center;
		min-block-size: var(--control-height);
		gap: var(--space-1);
		font: var(--text-label);
		color: var(--sift-accent-text);
	}
</style>
