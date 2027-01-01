<script lang="ts">
	/* WHY NOT BITS-UI: there is no widget here. */
	/* NOT ON THE GALLERY: this reads the one list of kept filters and writes to it, so a second live copy would act on the same rows. */

	import Button from '$lib/components/common/Button.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import { ASSET_WALL, savedSearches, type SavedSearch } from '$lib/search/saved-searches.svelte';
	import RenameDialog from '$lib/components/entity/RenameDialog.svelte';
	import { saveProblem } from '$lib/entity/records.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import FilterChip from './FilterChip.svelte';
	import SavedFilterButton from './SavedFilterButton.svelte';
	import { partsOf, written } from '$lib/search/query-parts';
	import { ChipOrder } from './filter-bar.svelte';
	import { stage } from './stage.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		kind?: string;
		wall?: string | null;
		fields?: readonly string[];
		current: string;
		inForce?: string | null;
		onapply: (query: string) => void;
		editable?: boolean;
		onflip?: (field: string, value: string) => void;
		ondrop?: (field: string, value: string) => void;
		onswitchmatch?: (field: string, value: string) => void;
	}

	let {
		current,
		inForce = null,
		onapply,
		kind = ASSET_WALL,
		wall = null,
		fields = undefined,
		editable = false,
		onflip,
		ondrop,
		onswitchmatch
	}: Props = $props();

	const keptHere = $derived(savedSearches.on(kind));

	$effect(() => {
		void savedSearches.ensure();
	});

	let renaming = $state.raw<SavedSearch | null>(null);
	let renameOpen = $state(false);
	let renameTo = $state('');

	let saving = $state(false);
	let updating = $state<string | null>(null);

	const editing = $derived(savedSearches.editing?.kind === kind ? savedSearches.editing : null);

	const holding = $derived(
		fields ? partsOf(editing?.draft ?? '', fields) : partsOf(editing?.draft ?? '')
	);

	const order = new ChipOrder();
	const chips = $derived(order.lay(holding, (part) => part));

	function apply(kept: SavedSearch) {
		onapply(kept.query);
	}

	function beginEdit(kept: SavedSearch) {
		savedSearches.editing = {
			id: kept.id,
			name: kept.name,
			draft: kept.query,
			kind: kept.kind ?? ASSET_WALL
		};
	}

	function stopEditing() {
		savedSearches.editing = null;
	}

	async function saveEdit() {
		const was = savedSearches.editing;
		if (!was || saving) return;
		saving = true;
		try {
			await savedSearches.update(was.name, was.draft, was.kind);
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't save the filter"), {
				tone: 'error',
				failure: error
			});
			return;
		} finally {
			saving = false;
		}
		stopEditing();
	}

	async function updateFromCurrent(kept: SavedSearch) {
		if (updating !== null) return;
		updating = kept.id;
		try {
			await savedSearches.update(kept.name, current, kept.kind ?? ASSET_WALL);
			toasts.show(`Updated the saved filter "${kept.name}"`, { tone: 'success' });
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't save the filter"), {
				tone: 'error',
				failure: error
			});
		} finally {
			updating = null;
		}
	}

	function startRename(kept: SavedSearch) {
		renaming = kept;
		renameTo = kept.name;
		renameOpen = true;
	}

	async function commitRename() {
		const wanted = renameTo.trim();
		if (!renaming || wanted === renaming.name) return;
		try {
			await savedSearches.rename(renaming.id, wanted);
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't rename the filter"), {
				tone: 'error',
				failure: error
			});
		}
	}

	async function openWith(kept: SavedSearch) {
		if (wall === null) return;
		const on = kept.opens_wall !== wall;
		try {
			await savedSearches.openWith(kept.id, on ? wall : null);
			toasts.show(
				on ? `This page now opens with "${kept.name}"` : 'This page now opens without a filter',
				{ tone: 'success' }
			);
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't change what this page opens with"), {
				tone: 'error',
				failure: error
			});
		}
	}

	async function remove(kept: SavedSearch) {
		try {
			await savedSearches.remove(kept.id);
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't delete the filter"), {
				tone: 'error',
				failure: error
			});
		}
	}
</script>

<section class="saved" aria-label="Saved filters">
	<SectionHeading band>Saved filters</SectionHeading>

	{#if keptHere.length === 0}
		<Empty scope="block">
			No saved filters yet. Select some filters, then click Add to saved filters.
		</Empty>
	{:else}
		<ul>
			{#each keptHere as kept (kept.id)}
				<li>
					<SavedFilterButton
						{kept}
						applied={kept.id === inForce}
						busy={updating === kept.id}
						onapply={apply}
						onupdate={updateFromCurrent}
						onedit={editable ? beginEdit : undefined}
						onrename={startRename}
						onremove={remove}
						onopenwith={wall === null ? undefined : openWith}
						opens={wall !== null && kept.opens_wall === wall}
					/>
				</li>
			{/each}
		</ul>
	{/if}

	{#if editing}
		<div class="editing" role="group" aria-label="Editing a saved filter">
			<SectionHeading band>Editing &ldquo;{editing.name}&rdquo;</SectionHeading>

			<p class="quiet">
				Change the filters in the {phoneWidth.yes ? 'rows' : 'columns'} above. This page doesn't change
				until you save.
			</p>

			<ul>
				{#each chips as entry (entry.key)}
					{@const part = entry.from}
					{@const one = entry.value}
					{@const value = written(part)}
					<li>
						<FilterChip
							field={part.field}
							values={[one]}
							of={part.values.length}
							all={part.all}
							excluded={part.excluded}
							onselect={onflip ? () => onflip(part.field, one) : undefined}
							onremove={ondrop ? () => ondrop(part.field, one) : undefined}
							onswitch={onswitchmatch ? () => onswitchmatch(part.field, value) : undefined}
						/>
					</li>
				{:else}
					<li><Chip size="sm" tone="quiet">Everything</Chip></li>
				{/each}
			</ul>

			<div class="decide">
				<Button tone="ghost" disabled={momentary(saving)} onclick={stopEditing}>Cancel</Button>
				<Button icon="save" busy={saving} onclick={() => void saveEdit()}>Save</Button>
			</div>
		</div>
	{/if}
</section>

<RenameDialog
	bind:open={renameOpen}
	named={renaming?.name ?? ''}
	consequence="This only changes the saved filter's name."
	bind:value={renameTo}
	maxlength={120}
	portalTo={stage.whatFillsTheWindow}
	onconfirm={() => void commitRename()}
/>

<style>
	.saved {
		display: grid;
		gap: var(--space-3);
		padding: var(--space-3);
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-lg);
	}

	ul {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.editing {
		display: grid;
		gap: var(--space-3);
		margin-inline: calc(var(--space-3) * -1);
		padding: var(--space-3) var(--space-3) 0;
		border-block-start: 1px solid var(--sift-line);
	}

	.decide {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-2);
	}
</style>
