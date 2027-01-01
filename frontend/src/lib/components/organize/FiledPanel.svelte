<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import { coverUrl } from '$lib/entity/art';
	import Avatar from '$lib/components/common/Avatar.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import { FirstFewEach } from '$lib/components/common/show-more.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import CardWall from '$lib/components/organize/CardWall.svelte';
	import DecisionCard from '$lib/components/organize/DecisionCard.svelte';
	import { libraryChanges } from '$lib/library/changes.svelte';
	import { decided } from '$lib/organize/organize.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import { filedWithoutAsking, takeBackFolder, type Filed } from '$lib/search/suggestions.svelte';
	import { momentary } from '$lib/tips/greyed';

	let filed = $state<Filed[]>([]);
	let taking = $state<string | null>(null);
	let loading = $state(true);
	let failed = $state(false);
	let failure: unknown = $state(null);

	async function load() {
		loading = true;
		failed = false;
		try {
			filed = (await filedWithoutAsking()) as Filed[];
		} catch (error) {
			[failed, failure] = [true, error];
		} finally {
			loading = false;
		}
	}

	$effect(() => {
		void libraryChanges.generation;
		void load();
	});

	const folderSteps = new FirstFewEach();

	function filedHref(personId: string, one: Filed): string {
		const narrowed = new URLSearchParams({ in: one.path || one.folder, enriched: 'folder' });
		return `/people/${encodeURIComponent(personId)}?${narrowed.toString()}`;
	}

	async function takeBack(one: Filed, person: string): Promise<void> {
		const key = `${one.folder_id}:${one.person_id}`;
		if (taking) return;
		taking = key;
		try {
			const taken = await takeBackFolder(one.folder_id, one.person_id);
			if (!taken.decision_id) {
				toasts.show('There was nothing left to undo');
			} else {
				const who = thing('person', one.person_id, person);
				decided(
					taken.files > 0
						? [`Removed ${files(taken.files)} from `, who]
						: ['Removed ', thing('folder', one.folder_id, one.path || one.folder), ' from ', who],
					taken.decision_id,
					{ after: load }
				);
			}
			await load();
		} catch (error) {
			toasts.show("Sift couldn't undo adding that folder", { tone: 'error', failure: error });
		} finally {
			taking = null;
		}
	}

	function files(count: number): string {
		return count === 1 ? '1 file' : `${count.toLocaleString()} files`;
	}

	const byPerson = $derived.by(() => {
		const held = new Map<string, { person: string; folders: Filed[]; cover: Filed }>();
		for (const one of filed) {
			const found = held.get(one.person_id);
			if (found) found.folders.push(one);
			else held.set(one.person_id, { person: one.person, folders: [one], cover: one });
		}
		return [...held.entries()].map(([id, group]) => ({
			id,
			...group,
			files: group.cover.person_files
		}));
	});
</script>

<section>
	{#if loading && filed.length === 0}
		<PanelLoading of="cards" />
	{:else if failed}
		<Problem
			{failure}
			message="Sift couldn't load folders added without asking. Reload the page to try again."
		/>
	{:else if filed.length === 0}
		<Empty scope="page" icon="folder_supervised" title="No folders added automatically">
			When Sift already recognizes the Person in a folder, it adds the folder's files to them and
			lists the folder here.
		</Empty>
	{:else}
		<CardWall>
			{#each byPerson as person (person.id)}
				<li>
					<DecisionCard opens="/people/{person.id}">
						<header class="who">
							<a class="portrait" href="/people/{person.id}" aria-label="Open {person.person}">
								<Avatar
									src={coverUrl(`/people/${person.id}`, person.cover.art, {
										assetId: person.cover.cover_asset_id,
										atMs: person.cover.cover_at_ms,
										uploadId: person.cover.cover_upload_id,
										frame: person.cover.cover_frame
									})}
									name={person.person}
									shape="face"
									decorative
									lazy
								/>
							</a>
							<div class="named">
								<a class="name" href="/people/{person.id}">{person.person}</a>
								<p class="tally data">
									{#if person.folders.length > 1}
										{counted(person.folders.length)} folders &middot;
									{/if}
									{files(person.files)}
								</p>
							</div>
						</header>
						<DataRows
							items={person.folders.slice(
								0,
								folderSteps.of(person.id, () => person.folders.length).shown
							)}
							key={(one: Filed) => one.path || one.folder}
							label="Folders added to {person.person}"
						>
							{#snippet row(one: Filed)}
								<DataRow compact>
									<span class="path">{one.path || one.folder}</span>
									{#snippet trailing()}
										<a
											class="data count"
											href={filedHref(person.id, one)}
											aria-label="Open the {files(one.files)} added from {one.path ||
												one.folder} on {person.person}'s page"
										>
											{files(one.files)}
										</a>
										<Button
											icon="undo"
											tone="ghost"
											busy={taking === `${one.folder_id}:${one.person_id}`}
											disabled={momentary(taking !== null)}
											aria-label={`Undo adding ${one.path || one.folder} to ${person.person}`}
											onclick={() => void takeBack(one, person.person)}
										>
											Undo
										</Button>
									{/snippet}
								</DataRow>
							{/snippet}
						</DataRows>
						<div class="steps">
							<ShowMore
								of={folderSteps.of(person.id, () => person.folders.length)}
								noun="folders"
							/>
						</div>
					</DecisionCard>
				</li>
			{/each}
		</CardWall>
	{/if}
</section>

<style>
	.who {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		min-inline-size: 0;
	}

	.steps {
		margin-block-start: auto;
		display: flex;
		justify-content: var(--card-actions-justify, flex-end);
	}

	.portrait {
		flex: none;
		inline-size: var(--space-12);
		block-size: var(--space-12);
		border-radius: var(--radius-md);
		overflow: hidden;
	}

	.named {
		min-inline-size: 0;
	}

	.name {
		font: var(--text-body);
		color: var(--sift-accent-text);
		text-decoration: none;
		overflow-wrap: anywhere;
	}

	.name:hover {
		text-decoration: underline;
	}

	.tally {
		margin: var(--space-1) 0 0;
		color: var(--sift-ink-3);
	}

	.data {
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}

	.path {
		overflow-wrap: anywhere;
	}

	.count {
		color: var(--sift-accent-text);
		text-decoration: none;
		white-space: nowrap;
	}

	.count:hover {
		text-decoration: underline;
	}
</style>
