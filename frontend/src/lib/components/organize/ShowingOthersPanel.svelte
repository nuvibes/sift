<script lang="ts">
	import { coverUrl } from '$lib/entity/art';
	import Avatar from '$lib/components/common/Avatar.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { FirstFewEach } from '$lib/components/common/show-more.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import Answers from '$lib/components/organize/Answers.svelte';
	import CardWall from '$lib/components/organize/CardWall.svelte';
	import DecisionCard from '$lib/components/organize/DecisionCard.svelte';
	import { libraryChanges } from '$lib/library/changes.svelte';
	import { decided } from '$lib/organize/organize.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import {
		answerShowingOthers,
		showingOthers,
		type OthersFolder,
		type OthersPerson
	} from '$lib/search/suggestions.svelte';
	import { momentary } from '$lib/tips/greyed';

	let people = $state<OthersPerson[]>([]);
	let answering = $state<string | null>(null);
	let loading = $state(true);
	let failed = $state(false);
	let failure: unknown = $state(null);

	async function load() {
		loading = true;
		failed = false;
		try {
			people = await showingOthers();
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

	function files(count: number): string {
		return count === 1 ? '1 file' : `${count.toLocaleString()} files`;
	}

	function waits(count: number): string {
		return count === 1
			? '1 more has an unnamed face'
			: `${count.toLocaleString()} more have an unnamed face`;
	}

	function folders(count: number): string {
		return count === 1 ? '1 folder' : `${count.toLocaleString()} folders`;
	}

	async function answer(
		person: OthersPerson,
		said: 'yes' | 'no',
		folder: OthersFolder | null
	): Promise<void> {
		if (answering) return;
		answering = `${person.person_id}:${folder?.folder_id ?? ''}`;
		try {
			const done = await answerShowingOthers(person.person_id, said, folder?.folder_id ?? null);
			const who = thing('person', person.person_id, person.person);
			if (done.running) {
				toasts.show(
					said === 'yes'
						? ['Removing ', who, ` from ${files(done.files)}`]
						: ['Keeping ', who, ` on ${files(done.files)}`],
					{ tone: 'success' }
				);
			} else if (!done.decision_id) {
				toasts.show('There was nothing left to review');
			} else {
				decided(
					said === 'yes'
						? ['Removed ', who, ` from ${files(done.files)}`]
						: ['Kept ', who, ` on ${files(done.files)}`],
					done.decision_id,
					{ after: load }
				);
			}
			await load();
		} catch (error) {
			toasts.show("Sift couldn't save that answer", { tone: 'error', failure: error });
		} finally {
			answering = null;
		}
	}
</script>

<section>
	{#if loading && people.length === 0}
		<PanelLoading of="cards" />
	{:else if failed}
		<Problem
			{failure}
			message="Sift couldn't load files showing other people. Reload the page to try again."
		/>
	{:else if people.length === 0}
		<Empty scope="page" icon="person_alert" title="No files with the wrong Person">
			If every face in a Person's files has someone else's name, Sift lists the folder here.
		</Empty>
	{:else}
		<CardWall>
			{#each people as person (person.person_id)}
				<li>
					<DecisionCard>
						<header class="who">
							<a
								class="portrait"
								href="/people/{person.person_id}"
								aria-label="Open {person.person}"
							>
								<Avatar
									src={coverUrl(`/people/${person.person_id}`, person.art, {
										assetId: person.cover_asset_id,
										atMs: person.cover_at_ms,
										uploadId: person.cover_upload_id,
										frame: person.cover_frame
									})}
									name={person.person}
									shape="face"
									decorative
									lazy
								/>
							</a>
							<div class="named">
								<a class="name" href="/people/{person.person_id}">{person.person}</a>
								{#if person.waiting > 0}
									<p class="tally data">{waits(person.waiting)}</p>
								{/if}
							</div>
						</header>
						{#if person.folders > 0}
							<div class="ask">
								<SectionHeading band level={3}>
									Remove {person.person} from {files(person.files)} in {folders(person.folders)}?
								</SectionHeading>
								<Answers
									yes={{
										label: 'Yes',
										icon: 'check',
										run: () => void answer(person, 'yes', null)
									}}
									rest={[
										{
											label: 'No',
											icon: 'close',
											run: () => void answer(person, 'no', null)
										}
									]}
									about={person.person}
									busy={answering === `${person.person_id}:`}
									disabled={momentary(answering !== null)}
								/>
							</div>
						{:else}
							<p class="why">
								These folders are named after {person.person}. Answer each one separately.
							</p>
						{/if}
						<div class="folder-rows">
							<DataRows
								items={person.rows.slice(
									0,
									folderSteps.of(person.person_id, () => person.rows.length).shown
								)}
								key={(one: OthersFolder) => one.folder_id}
								label="Folders that may be assigned to the wrong Person, added to {person.person}"
							>
								{#snippet row(one: OthersFolder)}
									<DataRow compact>
										<span class="where">
											<Tooltip label={one.path || one.folder} shrinks>
												<span class="path">{one.path || one.folder}</span>
											</Tooltip>
											{#if one.named_for}
												<span class="note">The folder is named after {person.person}</span>
											{/if}
										</span>
										{#snippet trailing()}
											<span class="data count">{files(one.files)}</span>
											<Answers
												yes={{
													label: 'Yes',
													icon: 'check',
													run: () => void answer(person, 'yes', one)
												}}
												rest={[
													{
														label: 'No',
														icon: 'close',
														run: () => void answer(person, 'no', one)
													}
												]}
												about="{person.person} in {one.path || one.folder}"
												tone="secondary"
												busy={answering === `${person.person_id}:${one.folder_id}`}
												disabled={momentary(answering !== null)}
											/>
										{/snippet}
									</DataRow>
								{/snippet}
							</DataRows>
						</div>
						<div class="steps">
							<ShowMore
								of={folderSteps.of(person.person_id, () => person.rows.length)}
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

	.ask {
		display: grid;
		gap: var(--space-2);
		justify-items: start;
	}

	.why {
		margin: 0;
		font: var(--text-data);
		color: var(--sift-ink-3);
	}

	.folder-rows {
		--row-subject-floor: 6rem;
	}

	.where {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: var(--space-1);
		min-inline-size: 0;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.where {
			white-space: normal;
		}
	}

	.path {
		display: block;
		overflow: hidden;
		text-overflow: ellipsis;
		overflow-wrap: anywhere;
	}

	.note {
		font: var(--text-data);
		color: var(--sift-ink-3);
		white-space: normal;
	}

	.count {
		color: var(--sift-ink-2);
		white-space: nowrap;
	}
</style>
