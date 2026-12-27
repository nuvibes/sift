<script lang="ts">
	/* Settings > User Management > a User's "Show what they can see": one line for the files they
	 * can see, the kinds shared with them with their counts, then what's restricted for them. Each
	 * kind opens on its things. Read only: Edit sharing on a thing is the one way to change it. */
	import { onMount } from 'svelte';
	import { DataRow, DataRows, Empty, Problem } from '$lib/components/common';
	import ShareDialog from '$lib/components/ShareDialog.svelte';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import { counted, filesSaid } from '$lib/entity/entity-counts';
	import type { ShareTarget, ShareableType } from '$lib/library/sharing';
	import GrantedKindList from './GrantedKindList.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { GRANTS_PAGE } from './Users.search';
	import { GRANTED_KINDS, readGranted, type GrantEffect, type Granted } from './user-grants.svelte';

	interface Props {
		user: string;
	}

	let { user }: Props = $props();

	let granted = $state<Granted | null>(null);
	let failed = $state(false);
	let failure = $state<unknown>(null);
	/* Which kind is open, under which heading: one at a time, as a row opens on the pane. */
	let open = $state<string | null>(null);
	/* Bumped after a share is written, so an open list reads again. */
	let round = $state(0);

	let sharing = $state<ShareTarget[]>([]);
	let shareOpen = $state(false);

	async function load() {
		try {
			granted = await readGranted(user);
			failed = false;
		} catch (error) {
			[failed, failure] = [true, error];
		}
	}
	onMount(() => void load());
	/* A share or restrict made anywhere, or a file that came or went, is said on the library bell. */
	whenChanged(libraryChanges, () => void applied());

	interface KindRow {
		kind: ShareableType;
		one: string;
		many: string;
		count: number;
	}

	function rowsOf(effect: GrantEffect): KindRow[] {
		const counts = granted?.kinds ?? [];
		return GRANTED_KINDS.flatMap((words) => {
			const found = counts.find((one) => one.kind === words.kind);
			const count = found ? (effect === 'share' ? found.shared : found.restricted) : 0;
			return count > 0 ? [{ ...words, count }] : [];
		});
	}

	function everything(effect: GrantEffect): boolean {
		const found = granted?.kinds.find((one) => one.kind === 'global');
		return found !== undefined && (effect === 'share' ? found.shared : found.restricted) > 0;
	}

	const headline = $derived.by(() => {
		if (!granted) return '';
		const seen = `${granted.username} can see ${filesSaid(granted.files)}.`;
		if (granted.hidden_files === 0) return seen;
		return `${seen} This guest has hidden ${counted(granted.hidden_files)} more.`;
	});

	function edit(target: ShareTarget) {
		sharing = [target];
		shareOpen = true;
	}

	async function applied() {
		await load();
		round += 1;
	}
</script>

{#snippet kinds(effect: GrantEffect, none: string)}
	{@const rows = rowsOf(effect)}
	{#if everything(effect)}
		<DataRows items={[GRANTS_PAGE.everything]} key={(one: string) => one} label={none} edges>
			{#snippet row(words: string)}
				<DataRow><span class="name">{words}</span></DataRow>
			{/snippet}
		</DataRows>
	{/if}
	{#if rows.length === 0 && !everything(effect)}
		<p class="note">{none}</p>
	{:else if rows.length > 0}
		<DataRows items={rows} key={(one: KindRow) => one.kind} label={none} folds edges>
			{#snippet row(one: KindRow)}
				{@const id = `${effect}:${one.kind}`}
				<DataRow
					figure={counted(one.count)}
					expanded={open === id}
					ontoggle={() => (open = open === id ? null : id)}
					toggleLabel={one.many}
				>
					<span class="name">{one.many}</span>
					{#snippet expansion()}
						{#if open === id}
							{#key round}
								<div class="things">
									<GrantedKindList
										{user}
										kind={one.kind}
										{effect}
										total={one.count}
										noun={[one.one, one.many.toLowerCase()]}
										onedit={edit}
									/>
								</div>
							{/key}
						{/if}
					{/snippet}
				</DataRow>
			{/snippet}
		</DataRows>
	{/if}
{/snippet}

{#if failed}
	<Problem
		{failure}
		message="What this guest can see couldn't be loaded. Reload the page to try again."
	/>
{:else if granted === null}
	<Empty busy scope="block">{GRANTS_PAGE.loading}</Empty>
{:else if granted.role === 'admin'}
	<p class="lede">{GRANTS_PAGE.admin}</p>
{:else}
	<p class="lede">{headline}</p>
	<SettingGroup heading={GRANTS_PAGE.shared} help={GRANTS_PAGE.sharedHelp}>
		{@render kinds('share', GRANTS_PAGE.noneShared)}
	</SettingGroup>
	<SettingGroup heading={GRANTS_PAGE.restricted} help={GRANTS_PAGE.restrictedHelp}>
		{@render kinds('restrict', GRANTS_PAGE.noneRestricted)}
	</SettingGroup>
{/if}

<ShareDialog bind:open={shareOpen} targets={sharing} onapplied={() => void applied()} />

<style>
	.lede {
		margin: var(--space-2) 0 var(--space-6);
		font: var(--text-body);
		color: var(--sift-ink-2);
	}

	.note {
		margin: var(--space-2) 0 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.name {
		font: var(--text-body);
		color: var(--sift-ink);
	}

	/* The kind's things, under the row that opened them. */
	.things {
		margin-block-start: var(--space-2);
		white-space: normal;
	}
</style>
