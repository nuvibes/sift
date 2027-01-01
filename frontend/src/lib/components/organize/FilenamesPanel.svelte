<script lang="ts" module>
	import type { Column } from '$lib/components/common/DataRows.svelte';

	const FILENAME_COLUMNS: readonly Column[] = [
		{ id: 'still', width: '44px' },
		{ id: 'who', width: 'minmax(0, 1fr)' },
		{ id: 'count', width: '8rem', align: 'end' },
		{ id: 'answers', width: '14rem', align: 'end' }
	];

	const PHONE_COLUMNS: readonly Column[] = [
		{ id: 'still', width: '44px' },
		{ id: 'who', width: 'minmax(0, 1fr)' }
	];

	const FILE_COLUMNS: readonly Column[] = [
		{ id: 'file', width: 'minmax(0, 1fr)' },
		{ id: 'undo', width: '6rem', align: 'end' }
	];
</script>

<script lang="ts">
	import { filesSaid } from '$lib/entity/entity-counts';
	import { goto } from '$app/navigation';
	import { page as address } from '$app/state';
	import { onDestroy, untrack } from 'svelte';

	import { openAssetInstead } from '$lib/player/asset-view';
	import { reveal } from '$lib/shell/motion.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Thumb from '$lib/components/organize/Thumb.svelte';
	import Answers from '$lib/components/organize/Answers.svelte';
	import type { OnPaging } from '$lib/components/common/Pager.svelte';
	import { anchorIn, rememberAnchor } from '$lib/grid/anchor';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import { answered, decided, undo } from '$lib/organize/organize.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import type { ToastPiece } from '$lib/components/common/toast-pieces';
	import {
		filingsFromFilenames,
		takeBackUsername,
		type FiledFromName,
		type FilenameGroup
	} from '$lib/search/suggestions.svelte';
	import { momentary } from '$lib/tips/greyed';

	const PER_PAGE = 24;

	let { onpaging }: { onpaging?: OnPaging } = $props();

	let groups = $state<FilenameGroup[]>([]);
	let total = $state(0);
	let loading = $state(true);
	let failed = $state(false);
	let failure: unknown = $state(null);
	const paging = new CardPaging(PER_PAGE);
	const path = address.url.pathname;
	let arriving = true;
	let undoing = $state<string | null>(null);
	let declining = $state<string | null>(null);
	let blank = $state<Record<string, boolean>>({});

	async function load() {
		failed = false;
		try {
			const page = await paging.fill(
				'',
				() => groups,
				(query) => {
					loading = true;
					return filingsFromFilenames(query);
				},
				(answer) => ({ rows: answer.groups, total: answer.total, offset: answer.offset })
			);
			if (page === null) return;
			groups = page.rows;
			total = page.total;
			paging.land(page.offset);
			rememberAnchor(address.url, path, groups[0]?.username_id, page.offset);
		} catch (error) {
			[failed, failure] = [true, error];
		} finally {
			loading = false;
		}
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
	let seen = untrack(() => answered.stamp);
	$effect(() => {
		const now = answered.stamp;
		if (now === seen) return;
		seen = now;
		untrack(() => void load());
	});

	$effect(() => {
		onpaging?.(paging.asPager(groups.length, total, 'usernames'));
	});
	onDestroy(() => onpaging?.(null));

	function usernameHref(group: FilenameGroup): string {
		return group.person_id
			? `/people/${encodeURIComponent(group.person_id)}`
			: `/browse?username=${encodeURIComponent(group.username_id)}`;
	}

	let unfolded = $state<Record<string, boolean>>({});

	function listOpen(group: FilenameGroup): boolean {
		return unfolded[group.username_id] ?? false;
	}

	function toggleList(group: FilenameGroup): void {
		unfolded[group.username_id] = !listOpen(group);
	}

	function listId(group: FilenameGroup): string {
		return `filed-under-${group.username_id}`;
	}

	function nameOf(group: FilenameGroup): string {
		return group.site ? `${group.username} on ${group.site}` : group.username;
	}

	function usernameOf(group: FilenameGroup): ToastPiece {
		const href = group.person_id
			? `/people/${encodeURIComponent(group.person_id)}`
			: `/browse?username=${encodeURIComponent(group.username_id)}`;
		return { text: nameOf(group), kind: 'username', id: group.username_id, href };
	}

	async function decline(group: FilenameGroup) {
		if (declining || undoing) return;
		declining = group.username_id;
		try {
			const taken = await takeBackUsername(group.username_id);
			if (taken.files === 0) {
				answered.changed();
				toasts.show('There was nothing left to undo');
			} else {
				decided(
					[`Removed ${filesSaid(taken.files)} from `, usernameOf(group)],
					taken.decision_id || null
				);
			}
		} catch (error) {
			toasts.show("Sift couldn't remove those files from the username", {
				tone: 'error',
				failure: error
			});
		} finally {
			declining = null;
		}
	}

	async function takeBack(file: FiledFromName, group: FilenameGroup) {
		if (!file.decision_id || undoing) return;
		undoing = file.asset_id;
		try {
			await undo(file.decision_id);
			answered.changed();
			toasts.show(['Removed from ', usernameOf(group)]);
		} catch (error) {
			toasts.show("Sift couldn't undo that change", { tone: 'error', failure: error });
		} finally {
			undoing = null;
		}
	}
</script>

<section>
	{#if loading && groups.length === 0}
		<PanelLoading of="rows" />
	{:else if failed}
		<Problem
			{failure}
			message="Sift couldn't load files enriched from filenames. Reload the page to try again."
		/>
	{:else if groups.length === 0}
		<Empty scope="page" icon="document_scanner" title="No files enriched from filenames">
			When a filename contains a Site's username, post or ID, Sift assigns the file to that username
			and lists it here.
		</Empty>
	{:else}
		{#key phoneWidth.yes}
			<DataRows
				items={groups}
				key={(group: FilenameGroup) => group.username_id}
				label="Usernames read from filenames"
				columns={phoneWidth.yes ? PHONE_COLUMNS : FILENAME_COLUMNS}
				folds
			>
				{#snippet row(group: FilenameGroup)}
					<DataRow
						cells={{ still, who, count, answers }}
						expanded={listOpen(group)}
						ontoggle={group.shown.length > 0 ? () => toggleList(group) : undefined}
						toggleLabel={`the files added to ${nameOf(group)}`}
					>
						{#snippet expansion()}
							{#if listOpen(group)}
								<div class="opened" id={listId(group)} transition:reveal>
									<div class="stills">
										{#each group.shown.filter((one) => !blank[one.asset_id]) as file (file.asset_id)}
											<Thumb
												kind="asset"
												id={file.asset_id}
												art={file.art}
												onmissing={() => (blank[file.asset_id] = true)}
											/>
										{/each}
									</div>
									<DataRows
										items={group.shown}
										key={(one: FiledFromName) => one.asset_id}
										label="Files added to {nameOf(group)}"
										columns={FILE_COLUMNS}
									>
										{#snippet row(one: FiledFromName)}
											<DataRow compact cells={{ file: fileName, undo: undoOne }} />
											{#snippet fileName()}
												<a
													class="file"
													href="/asset/{one.asset_id}"
													onclick={(event) => openAssetInstead(event, one.asset_id)}
												>
													{one.filename}
												</a>
											{/snippet}
											{#snippet undoOne()}
												{#if one.decision_id}
													<Button
														icon="undo"
														tone="ghost"
														busy={undoing === one.asset_id}
														disabled={momentary(undoing !== null)}
														aria-label={`Undo adding ${one.filename} to ${nameOf(group)}`}
														onclick={() => void takeBack(one, group)}
													>
														Undo
													</Button>
												{/if}
											{/snippet}
										{/snippet}
									</DataRows>
								</div>
							{/if}
						{/snippet}
					</DataRow>
					{#snippet still()}
						{#if group.shown[0]}
							<Thumb kind="asset" id={group.shown[0].asset_id} art={group.shown[0].art} />
						{/if}
					{/snippet}
					{#snippet who()}
						<!-- quirk: Svelte trims the line break between an element and the text beside it -->
						<span class="username">
							<a href={usernameHref(group)}>{group.username}</a>{#if group.site}{' '}<span
									class="on"
								>
									on {group.site}
								</span>{/if}
						</span>
						{#if phoneWidth.yes}
							<span class="under">{@render count()}{@render answers()}</span>
						{/if}
					{/snippet}
					{#snippet count()}
						<span class="count">{filesSaid(group.files)}</span>
					{/snippet}
					{#snippet answers()}
						<Answers
							yes={{ label: 'Open these files', run: () => void goto(usernameHref(group)) }}
							rest={[
								{
									label: 'No, remove from this username',
									icon: 'undo',
									run: () => void decline(group)
								}
							]}
							about={nameOf(group)}
							busy={declining === group.username_id}
							disabled={momentary(declining !== null || undoing !== null)}
						/>
					{/snippet}
				{/snippet}
			</DataRows>
		{/key}
	{/if}
</section>

<style>
	.username {
		font: var(--text-body);
		overflow-wrap: anywhere;
	}

	.count {
		color: var(--sift-ink-2);
	}

	.under {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-2);
		margin-block-start: var(--space-2);
	}

	.on {
		color: var(--sift-ink-3);
	}

	.opened {
		grid-column: 1 / -1;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		padding-block: var(--space-2);
		padding-inline-start: var(--space-3);
	}

	.stills {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-1);
	}

	.file {
		color: var(--sift-ink);
		text-decoration: none;
		overflow-wrap: anywhere;
	}

	.file:hover {
		text-decoration: underline;
	}
</style>
