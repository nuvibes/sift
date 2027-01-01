<script lang="ts">
	import { withinSentence } from '$lib/shell/within-sentence';
	import { onMount } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ChooseFile from '$lib/components/common/ChooseFile.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import ActionRow from './ActionRow.svelte';
	import { SAVING, backup } from './backup-state.svelte';
	import {
		rememberRoom,
		rememberRows,
		rememberedRoom,
		rememberedRows
	} from '$lib/shell/remembered.svelte';
	import Unread from './Unread.svelte';
	import { FIRST_FEW } from '$lib/components/common/first-few';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import DatabaseSwitcher from './DatabaseSwitcher.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SettingRow from './SettingRow.svelte';
	import FolderChoice from './FolderChoice.svelte';
	import { SettingsPanel } from './panel.svelte';
	import { COPY } from './Backup.search';
	import TaskWhen from './TaskWhen.svelte';
	import { onRecord } from '$lib/shell/when';
	import type { KeptFigure, UnmarkedBackup } from './backup-state.svelte';
	import KeptBackupList from './KeptBackupList.svelte';
	import { filesSaid } from '$lib/entity/entity-counts';
	import { size as sizeSaid } from '$lib/library/facts';
	import { recordOf } from '$lib/jobs/rows-of-task';
	import { taskList } from '$lib/jobs/tasks.svelte';
	import { imports } from '$lib/library/imports.svelte';
	import { bridge } from '$lib/bridge';
	import { explainAbsentRows, hiddenByTaskWhen } from '$lib/settings-ui/settings-anchor.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { sayWaiting } from '$lib/jobs/watch-download.svelte';
	import { GREYED, momentary } from '$lib/tips/greyed';

	const BACKUP_TASK = 'backup';

	const view = backup;
	const scheduleKeys = $derived(taskList.row(BACKUP_TASK)?.drawn_keys ?? []);
	const taskSaving = $derived(
		recordOf(taskList.row(BACKUP_TASK), imports.tasks)?.state === 'working'
	);
	const saving = $derived(view.exporting || view.working === SAVING || taskSaving);
	const held = $derived(view.busy || view.working !== null || taskSaving);
	const whyHeld = $derived(
		saving
			? GREYED.backupRunning
			: view.working === 'restore'
				? GREYED.restoreRunning
				: view.working === null
					? ''
					: GREYED.librariesBusy
	);

	const NONE_UNMARKED =
		"The settings above keep every backup in the folder, so there's nothing to list here.";
	$effect(() =>
		explainAbsentRows((key) =>
			key === 'backup.unmarked' && view.loaded && view.unmarked.length === 0
				? { because: NONE_UNMARKED, near: 'backup.now' }
				: null
		)
	);
	$effect(() =>
		explainAbsentRows((key) => {
			const task = taskList.row(BACKUP_TASK);
			return declarations.loading || !task
				? null
				: hiddenByTaskWhen(
						key,
						[task],
						(one) => declarations.entry(one)?.label,
						(value, label) => taskList.whenLabel(value, label)
					);
		})
	);

	const showsFolder = bridge.canShowInFolder();

	const declarations = new SettingsPanel();

	const FIGURES: [string, KeptFigure][] = [
		['backup.keep_daily', 'daily'],
		['backup.keep_weekly', 'weekly'],
		['backup.keep_monthly', 'monthly'],
		['backup.keep', 'keep']
	];
	const FOLDER_KEY = 'backup.folder';
	const INCLUDE_DETECTED_KEY = 'backup.include_detected_faces';

	let chosen = $state<File | null>(null);
	let restoreOpen = $state(false);

	onMount(() => {
		view.arrive();
		void taskList.ensure();
		void declarations.load();
	});
	whenChanged(settingChanges, () => {
		void view.load();
		void view.loadContents();
		void view.loadUnmarked();
		void view.loadKeeping();
	});

	const keptNow = $derived((view.keeping?.kept ?? []).filter((one) => one.reason !== 'by_hand'));
	const KEPT_ROWS = 'backup.kept';
	const UNDER_ROOM = 'backup.under';
	const keptRoom = rememberedRows(KEPT_ROWS, 0);
	const underRoom = rememberedRoom(UNDER_ROOM)?.[0] ?? null;
	let underBox = $state<HTMLElement>();
	$effect(() => {
		if (!view.loaded) return;
		rememberRows(KEPT_ROWS, keptNow.length);
		void [view.besideSiftData, view.unmarked.length];
		if (underBox && underBox.offsetHeight > 0) rememberRoom(UNDER_ROOM, underBox.offsetHeight);
	});

	let deleting = $state<UnmarkedBackup | null>(null);
	let deleteOpen = $state(false);

	function askToDelete(one: UnmarkedBackup) {
		deleting = one;
		deleteOpen = true;
	}

	async function doDelete() {
		if (!deleting) return;
		await view.deleteUnmarked(deleting.name);
		deleting = null;
		if (view.done) toasts.show(view.done);
		else if (view.problem) toasts.show(view.problem, { tone: 'error' });
	}

	async function setIncludeDetected(next: unknown) {
		await declarations.save(INCLUDE_DETECTED_KEY, Boolean(next));
		await view.loadContents();
	}

	const sayBytes = (bytes: number): string => sizeSaid(bytes) ?? '';

	const holds = $derived.by(() => {
		const taken = view.parts.filter((one) => one.included);
		if (taken.length === 0) return '';
		return taken
			.map((one) => {
				const size =
					one.files === null || one.bytes === null
						? COPY.measuring
						: `${filesSaid(one.files)}, ${sayBytes(one.bytes)}`;
				return `${withinSentence(one.label)} (${size})`;
			})
			.join(', ');
	});

	const REREAD_MS = 1_000;
	$effect(() => {
		if (!view.measuring || !view.parts) return;
		const again = setTimeout(() => void view.loadContents(), REREAD_MS);
		return () => clearTimeout(again);
	});

	function pickFile(file: File) {
		chosen = file;
		restoreOpen = true;
	}

	async function doRestore() {
		if (!chosen) return;
		await view.restore(chosen);
		chosen = null;
	}
</script>

<section>
	<div class="lede">
		<p>{COPY.lede[0]}<strong>{COPY.lede[1]}</strong>{COPY.lede[2]}</p>
		<MoreAbout>
			<p>{COPY.holds}</p>
			<p>{COPY.comesBack}</p>
		</MoreAbout>
	</div>

	<Problem message={view.problem} />
	{#if view.done}
		<p class="done" role="status">{view.done}</p>
	{/if}

	<SectionHeading id="backup.now">{COPY.now.name}</SectionHeading>
	<SettingGroup>
		<ActionRow
			label={COPY.now.row}
			help={COPY.fileHolds(holds)}
			action={COPY.now.button}
			icon="save"
			busy={saving}
			disabled={held}
			why={whyHeld}
			disclosure={COPY.fileMore}
			onclick={() => void view.exportNow()}
		/>
		{#if view.saving.running}
			<p class="saving" role="status">
				{view.saving.waiting
					? sayWaiting(view.saving.position)
					: view.saving.fraction > 0
						? COPY.now.saving(Math.round(view.saving.fraction * 100))
						: COPY.now.starting}
			</p>
		{/if}
		{#if view.saved}
			{@const saved = view.saved}
			<div class="saved" role="status">
				<p>{COPY.now.savedIn(saved.folder)}</p>
				{#if showsFolder}
					<Button
						tone="secondary"
						icon="folder"
						onclick={() => void bridge.showInFolder(saved.path)}
					>
						{COPY.now.show}
					</Button>
				{:else}
					<Button
						tone="secondary"
						icon="download"
						aria-label={COPY.now.copyLabel(saved.name)}
						onclick={() => view.copyOf(saved.name)}
					>
						{COPY.now.copy}
					</Button>
				{/if}
			</div>
		{/if}
		{#if !declarations.loading}
			{@const detected = declarations.entry(INCLUDE_DETECTED_KEY)}
			{#if detected}
				<SettingRow
					entry={detected}
					value={declarations.value(INCLUDE_DETECTED_KEY)}
					disabled={momentary(view.busy)}
					onchange={(next: unknown) => void setIncludeDetected(next)}
				/>
			{/if}
		{/if}
	</SettingGroup>

	<SectionHeading id="backup.automatic">{COPY.automatic}</SectionHeading>
	{#if view.loading}
		<Loading scope="part">
			{#if declarations.loading}
				<RowSkeleton look="setting" foot rows={FIGURES.length + scheduleKeys.length + 2} />
			{:else}
				<SettingGroup>
					<TaskWhen task={BACKUP_TASK} label={COPY.when} help="" />
					{#each [...scheduleKeys, ...FIGURES.map(([key]) => key), FOLDER_KEY] as key (key)}
						{@const entry = declarations.entry(key)}
						{#if entry}
							<LabelledRow label={entry.label ?? entry.key} help={entry.help ?? undefined}>
								<Unread />
								{#snippet foot()}<Unread of="line" />{/snippet}
							</LabelledRow>
						{/if}
					{/each}
				</SettingGroup>
			{/if}
		</Loading>
		<div style:min-block-size={underRoom === null ? null : `${underRoom}px`}>
			<SectionHeading>{COPY.kept.name}</SectionHeading>
			{#if keptRoom > 0}
				<Loading scope="part">
					<RowSkeleton look="setting" rows={Math.min(keptRoom, FIRST_FEW)} />
				</Loading>
			{:else}
				<p class="hint" aria-hidden="true"><Skeleton /></p>
			{/if}
		</div>
	{:else if !view.loaded}
		<Problem failure={view.failure} message={COPY.notLoaded} />
	{:else}
		<SettingGroup>
			<TaskWhen task={BACKUP_TASK} label={COPY.when} help="" />
			{#each scheduleKeys as key (key)}
				{@const entry = declarations.entry(key)}
				{#if entry}
					<SettingRow
						{entry}
						value={declarations.value(key)}
						onchange={(next: unknown) => void declarations.save(key, next)}
					/>
				{/if}
			{/each}
			{#each FIGURES as [key, field] (key)}
				{@const entry = declarations.entry(key)}
				{#if entry}
					<SettingRow
						{entry}
						value={view.pending?.[field] ?? view[field]}
						disabled={momentary(view.busy)}
						onchange={(next: unknown) => void view.changeFigure(field, Number(next))}
					/>
				{/if}
			{/each}
			{@const folder = declarations.entry(FOLDER_KEY)}
			{#if folder}
				<FolderChoice
					entry={folder}
					value={view.folder}
					empty={COPY.folderEmpty}
					reset={COPY.folderReset}
					onchange={(next) => void view.saveRules({ folder: next })}
				/>
			{/if}
		</SettingGroup>

		{#if view.pending && view.preview}
			{@const preview = view.preview}
			{@const days = preview.going.map((one) => onRecord(one.taken_at, { inline: true }))}
			<div class="going" role="region" aria-label={COPY.kept.name}>
				{#if preview.readable}
					<ActionRow
						label={COPY.kept.going(days, preview.going_bytes)}
						help={COPY.kept.says}
						action={COPY.kept.delete(preview.going.length)}
						actionLabel={COPY.kept.deleteLabel(preview.going.length)}
						destructive
						busy={view.busy}
						disabled={view.busy}
						onclick={() => void view.deleteListed()}
					/>
					<KeptBackupList
						backups={preview.going}
						label={COPY.kept.going(days, preview.going_bytes)}
					/>
				{:else}
					<p class="lead">{COPY.kept.unreadable}</p>
				{/if}
				<div class="acts">
					<Button tone="secondary" onclick={() => view.dropPending()}>{COPY.kept.cancel}</Button>
				</div>
			</div>
		{/if}

		<div bind:this={underBox}>
			<SectionHeading id="backup.kept">{COPY.kept.name}</SectionHeading>
			{#if keptNow.length === 0}
				<p class="hint">{COPY.kept.none}</p>
			{:else}
				<KeptBackupList backups={keptNow} label={COPY.kept.name} />
			{/if}

			{#if view.besideSiftData}
				<p class="hint">
					{COPY.besideData}
				</p>
			{/if}

			{#if view.unmarked.length > 0}
				<SectionHeading id="backup.unmarked">{COPY.unmarked.name}</SectionHeading>
				<p class="hint">{COPY.unmarked.says}</p>
				<SettingGroup>
					{#each view.unmarked as one (one.name)}
						{@const day = onRecord(one.taken_at)}
						<ActionRow
							label={day}
							help={one.name}
							note={sayBytes(one.size_bytes)}
							action={COPY.unmarked.action}
							actionLabel={COPY.unmarked.actionLabel(day)}
							destructive
							busy={view.busy && deleting?.name === one.name}
							disabled={momentary(view.busy)}
							onclick={() => askToDelete(one)}
						/>
					{/each}
				</SettingGroup>
			{/if}
		</div>
	{/if}

	<SectionHeading id="backup.restore">{COPY.restore.name}</SectionHeading>
	<SettingGroup>
		<LabelledRow label={COPY.restore.row} help={COPY.restore.help}>
			<Hint onlyWhy heading={COPY.restore.choose} sentence={whyHeld}>
				<ChooseFile
					accept=".zip,.sqlite3"
					disabled={held}
					label={COPY.restore.choose}
					onchoose={pickFile}
				>
					{COPY.restore.choose}
				</ChooseFile>
			</Hint>
		</LabelledRow>
	</SettingGroup>

	<DatabaseSwitcher part="import" />
</section>

<ConfirmDialog
	bind:open={restoreOpen}
	title={COPY.confirm.title}
	consequence={chosen ? COPY.confirm.consequence(chosen.name) : ''}
	confirmLabel={COPY.confirm.confirm}
	destructive
	onconfirm={doRestore}
/>

<ConfirmDialog
	bind:open={deleteOpen}
	title={COPY.unmarked.ask}
	consequence={deleting
		? view.recycleBin
			? COPY.unmarked.binned(deleting.name)
			: COPY.unmarked.forGood(deleting.name)
		: ''}
	confirmLabel={COPY.unmarked.confirm}
	destructive
	onconfirm={doDelete}
/>

<style>
	.lede {
		margin: 0 0 var(--space-4);
		color: var(--sift-ink-2);
		font: var(--text-body);
	}

	.lede > p {
		margin: 0;
	}

	.done {
		margin: 0 0 var(--space-4);
		color: var(--sift-ink);
		font: var(--text-body);
	}

	.saved {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
		padding: 0 0 var(--space-3);
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.saving {
		margin: 0;
		padding: 0 0 var(--space-3);
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.saved p {
		margin: 0;
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}

	.going {
		display: grid;
		gap: var(--space-2);
		margin: var(--space-3) 0 0;
		padding: var(--space-3);
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-md);
	}

	.going .lead {
		margin: 0;
		color: var(--sift-ink);
		font: var(--text-body);
	}

	.acts {
		display: flex;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-2);
	}

	.hint {
		margin: var(--space-2) 0 0;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}
</style>
