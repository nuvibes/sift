<script lang="ts">
	import { onMount } from 'svelte';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import SettingLink from '$lib/components/common/SettingLink.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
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
	let asked = $state(false);
	const steps = new FirstFew(() => folders.length);

	onMount(() => void load());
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
		} finally {
			asked = true;
		}
	}

	function labelFor(key: string): string {
		return labels[key] ?? key;
	}

	function answerOf(folder: FolderAnswers, key: string): string {
		if (!(key in folder.answers)) return FOLLOW;
		return folder.answers[key] ? 'on' : 'off';
	}

	function differences(folder: FolderAnswers): number {
		return Object.keys(folder.answers).length;
	}

	async function answer(folder: FolderAnswers, key: string, choice: string) {
		const was = { ...folder.answers };
		const next: Record<string, boolean | null> = {
			[key]: choice === FOLLOW ? null : choice === 'on'
		};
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

	export async function editRoot(rootId: string): Promise<void> {
		if (!loaded) await load();
		const folder = folders.find((one) => one.root_id === rootId);
		if (folder) edit(folder);
	}

	function ownOf(folder: FolderAnswers): string {
		const named = (on: boolean) =>
			Object.keys(folder.answers)
				.filter((key) => folder.answers[key] === on)
				.map(labelFor);
		return COPY.own(named(true), named(false));
	}

	const FOLDERS_ROW = settingsPath(resolveAddress('library', 'importing.folders'));
	const answering = $derived(
		loaded
			? folders
					.filter((folder) => differences(folder) > 0)
					.map((folder) => place(folder.name, FOLDERS_ROW))
			: null
	);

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
