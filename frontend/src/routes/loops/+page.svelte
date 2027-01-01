<script lang="ts">
	import { untrack } from 'svelte';
	import AssetGrid from '$lib/components/AssetGrid.svelte';
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import PickDialog from '$lib/components/common/PickDialog.svelte';
	import { tagConfirmLabel } from '$lib/components/common/pick-labels';
	import { clipTheStretch } from '$lib/edit/edit.svelte';
	import { libraryChanges } from '$lib/library/changes.svelte';
	import { LOOP_SOURCE, type GridItem } from '$lib/grid/grid.svelte';
	import { api } from '$lib/api/client';
	import { forgetLabel, forgetLoops } from '$lib/player/loops';
	import { session } from '$lib/shell/session.svelte';
	import { tags as tagStore, type Tag } from '$lib/entity/tags.svelte';
	import { pickRow } from '$lib/entity/entity-picture';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { FIELDS } from '$lib/search/search.svelte';
	import { page } from '$app/state';
	import type { components } from '$lib/api/schema';
	import { LOOP_WORDS, WallWords, wordsIn } from '$lib/components/shell/wall-words';
	import { momentary } from '$lib/tips/greyed';

	const FILTERING: ReadonlySet<string> = new Set<string>(['q', ...FIELDS]);
	const narrowed = $derived([...page.url.searchParams.keys()].some((name) => FILTERING.has(name)));

	const CALLED = LOOP_WORDS;
	let term = $state('');
	const called = $derived(wordsIn(page.url, CALLED));
	const words = new WallWords(CALLED);
	let settled = $state(wordsIn(page.url, CALLED));
	const asking = $derived<Record<string, string>>(settled ? { called: settled } : {});

	$effect(() => {
		const arrived = called;
		untrack(() => {
			settled = arrived;
			if (words.echoed(arrived)) return;
			term = arrived;
		});
	});

	const NOT_HERE = ['delete', 'move', 'compress', 'edit', 'tag'] as const;

	let naming = $state<{ id: string; was: string } | null>(null);
	let named = $state('');
	let busy = $state(false);

	function rename(id: string, was: string) {
		naming = { id, was };
		named = was;
	}

	let tagging = $state<{
		id: string;
		label: string;
		on: readonly { id: string; name: string }[];
	} | null>(null);

	$effect(() => {
		const stale = !tagStore.loaded;
		untrack(() => {
			if (stale && !tagStore.loading) void tagStore.load();
		});
	});

	function forgetVerbs(ids: string[], grid: { forget: (id: string) => void }) {
		return [
			{
				id: 'forget',
				label: forgetLabel(ids.length),
				icon: 'delete' as const,
				destructive: true,
				run: () => void forgetLoops(ids, grid.forget)
			}
		];
	}

	function tagTheMark(item: GridItem) {
		tagging = {
			id: item.id,
			label: item.original_filename ?? 'this Loop',
			on: item.tags ?? []
		};
	}

	const offerable = $derived(
		tagStore.items
			.filter((tag) => !(tagging?.on ?? []).some((on) => on.id === tag.id))
			.map((tag) => pickRow('tag', tag))
	);

	function closeTagging(next: boolean) {
		if (!next) tagging = null;
	}

	async function putOn(mark: { id: string }, chosen: { id: string }[]) {
		try {
			for (const tag of chosen) {
				await api.post<Tag[]>(`/loops/${mark.id}/tags`, { body: { tag_id: tag.id, add: true } });
			}
			libraryChanges.changed();
		} catch (error) {
			toasts.show("Sift couldn't add those Tags", { tone: 'error', failure: error });
		}
	}

	async function cutTheMark(item: GridItem) {
		const asset = item.asset_id;
		const from = item.start_ms ?? 0;
		const to = item.end_ms ?? 0;
		if (!asset) return;
		const cut = await clipTheStretch(asset, from, to - from, { asLoop: true });
		toasts.show(cut.made ? 'Saving this Loop as a clip' : cut.because, {
			tone: cut.made ? 'success' : 'error'
		});
	}

	async function saveName(event: SubmitEvent) {
		event.preventDefault();
		const wanted = naming;
		if (!wanted || busy) return;
		busy = true;
		try {
			await api.put(`/loops/${wanted.id}`, { body: { name: named.trim() || null } });
			naming = null;
			named = '';
			libraryChanges.changed();
		} catch (error) {
			toasts.show("Sift couldn't rename that loop", { tone: 'error', failure: error });
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head><title>Loops</title></svelte:head>

<AssetGrid
	source={LOOP_SOURCE}
	hideVerbs={NOT_HERE}
	extraVerbs={forgetVerbs}
	menuExtraGrouped
	query={asking}
	filesQuery={{}}
	words={CALLED}
	icon="all_inclusive"
	title="Loops"
	empty={settled
		? `No Loops match "${settled}".`
		: narrowed
			? 'No Loops match these filters.'
			: 'No Loops yet. A Loop is a section of a video you can play on repeat. To save one, set its start and end in the player.'}
	pinnable
>
	{#snippet tools()}
		<WallControls
			noun="Loop"
			plural="Loops"
			bind:term
			onsettled={(typed) => {
				settled = typed.trim();
				words.write(page.url, typed);
			}}
		/>
		{#if naming}
			{@const wanted = naming}
			<form onsubmit={saveName}>
				<Field label="What this Loop is called" hideLabel>
					{#snippet control({ id, describedBy })}
						<TextInput
							{id}
							bind:value={named}
							maxlength={120}
							placeholder={wanted.was || 'Name this Loop'}
							autocomplete="off"
							{describedBy}
						/>
					{/snippet}
				</Field>
				<Button type="submit" tone="primary" icon="save" disabled={momentary(busy)}>Save</Button>
				<Button onclick={() => (naming = null)}>Cancel</Button>
			</form>
		{/if}
	{/snippet}

	{#snippet menuExtra(item, grid)}
		{#if session.isAdmin}
			<ContextMenuGroup>
				<ContextMenuItem
					label="Tag this Loop"
					icon="shoppingmode"
					onselect={() => tagTheMark(item)}
				/>
			</ContextMenuGroup>
		{/if}
		{#if item.whole === false}
			<ContextMenuGroup>
				<ContextMenuItem
					label="Save as a clip"
					icon="content_cut"
					onselect={() => void cutTheMark(item)}
				/>
			</ContextMenuGroup>
		{/if}
		<ContextMenuGroup>
			<ContextMenuItem
				label="Rename this Loop"
				icon="edit_square"
				onselect={() => rename(item.id, item.name ?? '')}
			/>
		</ContextMenuGroup>
	{/snippet}
</AssetGrid>

{#if tagging}
	{@const mark = tagging}
	<PickDialog
		bind:open={() => tagging !== null, closeTagging}
		title="Tag this Loop"
		subject={mark.on.length
			? `These Tags apply to the Loop, not to ${mark.label}. Already added: ${mark.on.map((one) => one.name).join(', ')}.`
			: `These Tags apply to the Loop, not to ${mark.label}.`}
		choices={offerable}
		placeholder="Tag name"
		createLabel="Create"
		kind="tag"
		confirmLabel={tagConfirmLabel}
		onpick={(chosen) => void putOn(mark, chosen)}
		oncreate={(name) => tagStore.create(name)}
	/>
{/if}

<style>
	form {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
	}
</style>
