<script lang="ts">
	/* One folder answering differently from the rest of the library. */
	import { onMount } from 'svelte';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import {
		FirstFew,
		HistorySentence,
		Loading,
		Note,
		RowSkeleton,
		Select,
		SettingLink,
		ShowMore
	} from '$lib/components/common';
	import { pieceOf, place } from '$lib/components/common/toast-pieces';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import ActionRow from './ActionRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { drilldown } from './drilldown.svelte';
	import { labelFor as sectionLabel, resolveAddress, settingsPath } from './sections';
	import { refusalOf } from '$lib/settings-ui/settings';
	import { fetchFolderAnswers, setFolderAnswers, type FolderAnswers } from '$lib/library/importing';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { COPY } from './ImportingFolders.search';

	interface Props {
		/** Drawn on Tasks, where the group used to be: one row saying how many folders answer for
		 *  themselves, with a link to Folders, where they are set. */
		pointer?: boolean;
	}

	let { pointer = false }: Props = $props();

	const FOLLOW = '__follow__';

	const CHOICES = [
		{ value: FOLLOW, label: COPY.follow },
		{ value: 'on', label: COPY.on },
		{ value: 'off', label: COPY.off }
	];

	let folders = $state<FolderAnswers[]>([]);
	let keys = $state<string[]>([]);
	let labels = $state<Record<string, string>>({});
	let helps = $state<Record<string, string>>({});
	let open = $state<string | null>(null);
	let loaded = $state(false);
	/* Answered, read or not: until then the group says nothing about how many folders there are. */
	let asked = $state(false);
	/* The first few folders, and the next few a press. */
	const steps = new FirstFew(() => folders.length);

	onMount(() => void load());
	/* A folder's answer changed on another tab: the settings bell (`importing.store`). */
	whenChanged(settingChanges, () => void load());

	async function load() {
		try {
			const answered = await fetchFolderAnswers();
			folders = answered.folders;
			keys = answered.keys;
			labels = answered.labels ?? {};
			helps = answered.helps ?? {};
			loaded = true;
		} catch {
			// Left empty.
		} finally {
			asked = true;
		}
	}

	/* The server's words for each key on a folder's page: for a key retired into a task's When, what
	   a folder's answer does (only what happens as a file arrives), declared where it was retired. */
	function labelFor(key: string): string {
		return labels[key] ?? key;
	}

	function answerOf(folder: FolderAnswers, key: string): string {
		if (!(key in folder.answers)) return FOLLOW;
		return folder.answers[key] ? 'on' : 'off';
	}

	/** How many switches this folder answers for itself. What its row says without opening it. */
	function differences(folder: FolderAnswers): number {
		return Object.keys(folder.answers).length;
	}

	async function answer(folder: FolderAnswers, key: string, choice: string) {
		const was = { ...folder.answers };
		const next: Record<string, boolean | null> = {
			[key]: choice === FOLLOW ? null : choice === 'on'
		};
		// Shown immediately and put back on a refusal, the same way the pane's own switches are: a
		// control that waits for the server before moving reads as broken on a slow disk.
		if (choice === FOLLOW) delete folder.answers[key];
		else folder.answers[key] = choice === 'on';
		folders = [...folders];
		try {
			const saved = await setFolderAnswers(folder.root_id, next);
			folder.answers = saved.answers;
			folders = [...folders];
		} catch (error) {
			folder.answers = was;
			folders = [...folders];
			toasts.show(refusalOf(error), { tone: 'error', failure: error });
		}
	}

	function edit(folder: FolderAnswers) {
		open = folder.root_id;
		drilldown.open(folder.name, page, COPY.edit);
	}

	/** Open one library folder's page by its root, as its menu on Folders does. */
	export async function editRoot(rootId: string): Promise<void> {
		if (!loaded) await load();
		const folder = folders.find((one) => one.root_id === rootId);
		if (folder) edit(folder);
	}

	/** What this folder answers for itself, by the settings' names. */
	function ownOf(folder: FolderAnswers): string {
		const named = (on: boolean) =>
			Object.keys(folder.answers)
				.filter((key) => folder.answers[key] === on)
				.map(labelFor);
		return COPY.own(named(true), named(false));
	}

	/* The folders that answer something for themselves, each the way to where that is set: what the
	   row on Tasks says. */
	const FOLDERS_ROW = settingsPath(resolveAddress('library', 'importing.folders'));
	const answering = $derived(
		loaded
			? folders
					.filter((folder) => differences(folder) > 0)
					.map((folder) => place(folder.name, FOLDERS_ROW))
			: null
	);

	/* The folder being edited, read out of the list rather than copied into a field of its own,
	   so an answer saved on the sub-page is the same object the row behind it reads. */
	const editing = $derived(folders.find((one) => one.root_id === open) ?? null);
</script>

{#snippet page()}
	{#if editing}
		<SettingGroup help={COPY.pageHelp}>
			{#each keys as key (key)}
				<LabelledRow label={labelFor(key)} help={helps[key]}>
					<Select
						value={answerOf(editing, key)}
						options={CHOICES}
						label={labelFor(key)}
						onValueChange={(choice) => answer(editing, key, choice)}
					/>
				</LabelledRow>
			{/each}
		</SettingGroup>
	{/if}
{/snippet}

{#if pointer}
	{#snippet which()}
		<HistorySentence pieces={COPY.pointer.answering(answering ?? []).map(pieceOf)} />
	{/snippet}
	<LabelledRow
		id="tasks.folder-settings"
		label={COPY.heading}
		help={COPY.pointer.help(answering && answering.length)}
		foot={answering?.length ? which : undefined}
	>
		<SettingLink section="library" setting="importing.folders">
			{COPY.pointer.link}
			{sectionLabel('library')}
		</SettingLink>
	</LabelledRow>
{:else}
	<!-- Always drawn, so its address lands on a library with no folders yet; a first few folders,
	     so the folder list above still reads first. -->
	<SettingGroup id="importing.folders" heading={COPY.heading} help={COPY.intro}>
		{#if !asked}
			<Loading scope="part"><RowSkeleton look="setting" rows={1} /></Loading>
		{:else if folders.length === 0}
			<Note>{COPY.none}</Note>
		{:else}
			{#each steps.of(folders) as folder (folder.root_id)}
				<ActionRow
					label={folder.name}
					action={COPY.edit}
					actionLabel={COPY.editNamed(folder.name)}
					note={differences(folder) === 0 ? COPY.follows : undefined}
					onclick={() => edit(folder)}
				>
					{#if differences(folder) > 0}<p>{ownOf(folder)}</p>{/if}
				</ActionRow>
			{/each}
			<ShowMore of={steps} noun={COPY.noun} />
		{/if}
	</SettingGroup>
{/if}
