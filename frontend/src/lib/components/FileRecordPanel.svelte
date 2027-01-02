<script lang="ts">
	/* NOT ON THE GALLERY: a piece of `AssetView`, exempt as the dynamic host. */
	import Copyable from '$lib/components/record/Copyable.svelte';
	import RecordGrid from '$lib/components/record/RecordGrid.svelte';
	import MusicSource from '$lib/components/record/MusicSource.svelte';
	import Disagreements from '$lib/components/record/Disagreements.svelte';
	import PathText from '$lib/components/PathText.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Fold from '$lib/components/common/Fold.svelte';
	import HistoryList from '$lib/components/common/HistoryList.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import Tabs from '$lib/components/common/Tabs.svelte';
	import type { TabChoice } from '$lib/components/common/Tabs.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { session } from '$lib/shell/session.svelte';
	import type { components } from '$lib/api/schema';
	import {
		appliesToKind,
		fields,
		filledIn,
		inGroup,
		type FieldGroup
	} from '$lib/entity/records.svelte';
	import { waitingText } from '$lib/entity/reconcile.svelte';
	import type { FileHistory } from './file-history.svelte';
	import { counted } from '$lib/entity/entity-counts';

	interface Props {
		file: components['schemas']['AssetDetail'];
		shownId: string;
		onlySite: string | null;
		tab: string;
		editing: boolean;
		adding: string | null;
		formId: string;
		values: Record<string, unknown>;
		thread: FileHistory;
		current: () => string;
		onchoose: (tab: string) => void;
		onedit: (field: string | null) => void;
		onclose: () => void;
		onsave: (draft: Record<string, unknown>) => Promise<void>;
		onreload: () => Promise<void>;
	}

	let {
		file,
		shownId,
		onlySite,
		tab = $bindable(),
		editing,
		adding,
		formId,
		values,
		thread,
		current,
		onchoose,
		onedit,
		onclose,
		onsave,
		onreload
	}: Props = $props();

	function filledCount(group: FieldGroup): number {
		return fields
			.drawn('asset')
			.filter(
				(one) =>
					inGroup(one, group) && appliesToKind(one, file.media_type) && filledIn(values[one.key])
			).length;
	}

	const mediaCount = $derived(filledCount('media'));
	const name = $derived(file.filename ?? file.original_filename ?? 'a file with no name');

	const tabs = $derived<TabChoice[]>([
		{ id: 'about', label: 'About', count: filledCount('record') },
		{ id: 'media', label: 'Media', count: mediaCount, disabled: editing },
		{
			id: 'history',
			label: 'History',
			count: thread.total ?? undefined,
			attention:
				(file.disagreements ?? 0) > 0
					? waitingText(file.disagreements ?? 0, file.disagreement_boxes ?? [])
					: undefined,
			disabled: editing,
			scrolls: true
		}
	]);
</script>

{#snippet inside(which: string)}
	{#if which === 'about'}
		{#if file.where}
			<div class="location">
				<span class="location-label">Location</span>
				<p class="location-path">
					<Copyable text={file.where} what="The file's location">
						<PathText path={file.where} />
					</Copyable>
				</p>
			</div>
		{/if}
		<RecordGrid
			subject="asset"
			{formId}
			{values}
			{editing}
			group="record"
			onadd={session.isAdmin ? (key) => onedit(key) : undefined}
			focusField={adding}
			label="File info"
			{onsave}
			oncancel={onclose}
		>
			{#snippet under(one)}
				{#if one.key === 'music'}
					<MusicSource
						source={file.music_source}
						from={file.music_from}
						site={onlySite}
						onundo={file.music_undo
							? () =>
									void thread.undo(
										file.music_undo!,
										{ what: `Shared with ${file.music_from?.name ?? 'another file'}` },
										onreload
									)
							: undefined}
						undoing={thread.undoing !== null && thread.undoing === file.music_undo?.id}
					/>
				{/if}
			{/snippet}
		</RecordGrid>
	{:else if which === 'media'}
		{#if mediaCount === 0}
			{#if fields.loaded}
				<Empty scope="block" icon="info">Sift hasn't processed this file yet.</Empty>
			{/if}
		{:else}
			<RecordGrid
				subject="asset"
				{values}
				group="media"
				mediaType={file.media_type ?? null}
				onlyFilled
				label="Media details"
			/>
		{/if}
		{#if file.fingerprint_verdict}
			<Note tone="caution">
				Sift couldn't process this file, so it can't find duplicates of it. {file.fingerprint_verdict}
			</Note>
		{/if}
	{:else}
		<div class="thread">
			{#if session.isAdmin}
				<Disagreements subject="asset" localId={shownId} onwritten={() => void onreload()} />
			{/if}
			{#if thread.failed}
				<Problem failure={thread.failure} message="Sift couldn't load this file's history." />
			{:else if thread.events === null}
				<Empty scope="block" busy>Loading the history of {name}</Empty>
			{:else}
				<HistoryList
					events={[...thread.events].reverse()}
					undoing={thread.undoing}
					onundo={(event) => {
						if (event.undo) void thread.undo(event.undo, event, onreload);
					}}
					own={{ kind: 'asset', id: shownId }}
					emptyText="No history for {name} yet."
				/>
				{#if thread.mayGoFurther}
					<Button
						tone="link"
						busy={thread.widening}
						onclick={() => void thread.showEarlier(current)}
					>
						Show {counted(thread.nextEarlier)} earlier {thread.nextEarlier === 1
							? 'event'
							: 'events'}
					</Button>
				{/if}
			{/if}
		</div>
	{/if}
{/snippet}

<Fold
	section
	weight={450}
	summary="File info"
	remember="sift.file.fold.record"
	ontoggle={(open) => {
		if (!open) onclose();
	}}
>
	{#snippet leading()}
		{#if session.isAdmin && !editing}
			<Button icon="edit" tone="ghost" onclick={() => onedit(null)}>Edit</Button>
		{/if}
	{/snippet}
	{#snippet actions()}
		{#if session.isAdmin && editing}
			<Button type="button" tone="ghost" onclick={onclose}>Cancel</Button>
			<Button type="submit" form={formId} tone="primary" icon="save">Save</Button>
		{/if}
	{/snippet}
	<Panel inset="md" corner="lg">
		<div class="record">
			<div class="panes">
				<Tabs
					size="panel"
					look="segmented"
					{tabs}
					bind:value={tab}
					onchange={onchoose}
					label="File details"
					fits={phoneWidth.yes}
				>
					{#snippet pane(which)}
						{#if phoneWidth.yes}
							{@render inside(which)}
						{:else}
							<Scroller>{@render inside(which)}</Scroller>
						{/if}
					{/snippet}
				</Tabs>
			</div>
		</div>
	</Panel>
</Fold>

<style>
	.record {
		display: grid;
		grid-template-rows: minmax(0, 1fr);
		min-block-size: 0;
	}

	.panes {
		display: grid;
		grid-template-rows: minmax(0, 1fr);
		min-block-size: 0;
	}

	.thread {
		padding-inline-end: var(--space-3);
	}

	.location {
		display: grid;
		align-items: center;
		gap: var(--space-1) var(--space-3);
		margin-bottom: var(--space-3);
	}

	.location-label {
		grid-column: 1 / -1;
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	.location-path {
		margin: 0;
		font: var(--text-body-sm);
		overflow-wrap: anywhere;
	}
</style>
