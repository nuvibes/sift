<script lang="ts">
	/*
	 * Files Sift added to a person that show only other people: every face on them has a name, and
	 * none is the person's.
	 *
	 * One card a person. The card leads with its own question, whose Yes covers every folder Sift
	 * added by faces alone in one press; the folders are the detail under it, each a quiet answer. A folder named for the person comes after and is its own press:
	 * the person may simply be out of the frame there. Yes removes the person from the files; No
	 * keeps the person on them. Each is one decision, and its toast carries the Undo.
	 */
	import { coverUrl } from '$lib/entity/art';
	import {
		Avatar,
		DataRow,
		DataRows,
		Empty,
		FirstFewEach,
		Problem,
		SectionHeading,
		ShowMore,
		Tooltip
	} from '$lib/components/common';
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
	/** The answer on its way, by person and folder. One at a time. */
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

	/* And again whenever the library changes underneath: a face named elsewhere ends a row here. */
	$effect(() => {
		void libraryChanges.generation;
		void load();
	});

	const folderSteps = new FirstFewEach();

	function files(count: number): string {
		return count === 1 ? '1 file' : `${count.toLocaleString()} files`;
	}

	/** The files left out of the question until their last face has a name. */
	function waits(count: number): string {
		return count === 1
			? '1 more has a face with no name yet'
			: `${count.toLocaleString()} more have a face with no name yet`;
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
				toasts.show('There was nothing left to answer');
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
			message="Files showing other people couldn't be loaded. Reload the page to try again."
		/>
	{:else if people.length === 0}
		<Empty scope="page" icon="person_alert" title="No files showing other people">
			Sift lists a folder here when it added a file to a person and every face on the file is named
			as another person.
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
								Each folder here is named for {person.person}, so answer each in its row.
							</p>
						{/if}
						<div class="folder-rows">
							<DataRows
								items={person.rows.slice(
									0,
									folderSteps.of(person.person_id, () => person.rows.length).shown
								)}
								key={(one: OthersFolder) => one.folder_id}
								label="Folders with files showing other people, added to {person.person}"
							>
								{#snippet row(one: OthersFolder)}
									<DataRow compact>
										<span class="where">
											<Tooltip label={one.path || one.folder} shrinks>
												<span class="path">{one.path || one.folder}</span>
											</Tooltip>
											{#if one.named_for}
												<span class="note">The folder is named for {person.person}</span>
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

	/* The person's question and its answer, the card's one main action, above the folders. */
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

	/* A card is narrower than a page: a lower floor keeps a row's count and answer on its line. */
	.folder-rows {
		--row-subject-floor: 6rem;
	}

	/* One column no wider than the row gives it, or a long path would widen the note past the cut. */
	.where {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: var(--space-1);
		min-inline-size: 0;
	}

	/* On a phone a path and its note are read whole, so they wrap. */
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

	/* Read whole at any width: it is why the row is its own press. */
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
