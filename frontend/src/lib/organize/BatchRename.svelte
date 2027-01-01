<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'BatchRename',
		category: 'composition',
		role: 'the sheet that renames many files from one template, with every new name shown before anything moves',
		basis: 'own',
		states: ['planning', 'clashes', 'refused', 'as a task']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: not a control. */
	import Button from '$lib/components/common/Button.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { ApiError } from '$lib/api/client';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { place, type ToastPiece } from '$lib/components/common/toast-pieces';
	import CopiesChoice from '$lib/components/CopiesChoice.svelte';
	import { copiesOf, type FileCopy } from '$lib/organize/copies';
	import { undo as undoDecision, undoneLine } from '$lib/organize/organize.svelte';
	import { counted, filesSaid } from '$lib/entity/entity-counts';
	import {
		MOST_FILES,
		ON_CLASH,
		STARTING_TEMPLATE,
		WORD_ORDER,
		startingTemplate,
		applyRename,
		folderFiles,
		insertWord,
		keptSaid,
		previewRename,
		renamedSaid,
		rowNote,
		summary,
		type OnClash,
		type RenamePreview,
		type RenameRow
	} from './batch-rename';
	import { GREYED, momentary } from '$lib/tips/greyed';
	import { sentenceOf } from '$lib/tips/hints';

	interface Props {
		open?: boolean;
		assetIds?: readonly string[];
		folderId?: string | null;
		ondone?: () => void;
		preview?: typeof previewRename;
	}

	let {
		open = $bindable(false),
		assetIds = [],
		folderId = null,
		ondone,
		preview = previewRename
	}: Props = $props();

	let template = $state(STARTING_TEMPLATE);
	let onClash = $state<OnClash>('number');
	let plan = $state<RenamePreview | null>(null);
	let problem = $state<string | undefined>(undefined);
	let busy = $state(false);
	let files = $state<string[]>([]);
	let box = $state<HTMLInputElement | null>(null);

	let copies = $state<FileCopy[] | null>(null);
	let copy = $state<string | null>(null);

	$effect(() => {
		if (!open) return;
		template = STARTING_TEMPLATE;
		onClash = 'number';
		plan = null;
		problem = undefined;
		copies = null;
		copy = null;
		void gather();
	});

	let opening = 0;

	async function gather() {
		const mine = ++opening;
		let gathered: string[];
		if (folderId) {
			try {
				gathered = await folderFiles(folderId);
			} catch (failure) {
				if (mine !== opening) return;
				problem = said(failure, "Sift couldn't load the folder's files.");
				return;
			}
		} else gathered = assetIds.slice(0, MOST_FILES);
		if (mine !== opening) return;
		files = gathered;
		template = startingTemplate(gathered.length);
		let found: FileCopy[] = [];
		try {
			if (gathered.length === 1) found = await copiesOf(gathered[0]);
		} catch (failure) {
			if (mine === opening)
				problem = said(failure, "Sift couldn't tell which folders the file is in.");
			return;
		}
		if (mine !== opening) return;
		const several = found.length > 1;
		const free = several ? found.filter((one) => one.reason === null) : [];
		copy = several ? (free[0] ?? found[0]).location_id : null;
		copies = free;
	}

	let asked = 0;
	let waiting: ReturnType<typeof setTimeout> | undefined;

	$effect(() => {
		const words = template;
		const rule = onClash;
		const batch = files;
		const chosen = copy;
		if (!open || batch.length === 0 || copies === null) return;
		clearTimeout(waiting);
		waiting = setTimeout(() => void ask(batch, words, rule, chosen), PAUSE_MS);
		return () => clearTimeout(waiting);
	});

	const PAUSE_MS = 250;

	async function ask(batch: string[], words: string, rule: OnClash, chosen: string | null) {
		const mine = ++asked;
		if (!words.trim()) {
			problem = 'Enter at least one word in the box.';
			return;
		}
		try {
			const answer = await preview(batch, words, rule, chosen);
			if (mine !== asked) return;
			plan = answer;
			problem = undefined;
		} catch (failure) {
			if (mine !== asked) return;
			problem = said(failure, "Sift couldn't create the new names.");
		}
	}

	function said(failure: unknown, fallback: string): string {
		return failure instanceof ApiError && failure.detail ? failure.detail : fallback;
	}

	const words = $derived(
		plan
			? WORD_ORDER.filter((word) => word in plan!.words && !(one && word === 'n'))
			: ([] as string[])
	);

	function press(word: string) {
		const from = box?.selectionStart ?? template.length;
		const to = box?.selectionEnd ?? from;
		const put = insertWord(template, from, to, word);
		template = put.text;
		queueMicrotask(() => {
			box?.focus();
			box?.setSelectionRange(put.caret, put.caret);
		});
	}

	const quoted = (called?: string | null) => (called ? `"${called}"` : null);

	const one = $derived(files.length === 1);
	const name = $derived(one ? quoted(plan?.rows[0]?.before) : null);
	const heading = $derived(`Rename ${name ?? filesSaid(files.length)}`);
	const lede = $derived(
		one
			? `${name ?? 'The file'} gets a new name from the template below. The file stays in the same folder.`
			: 'Each file gets a new name from the template below. The files stay in the same folder.'
	);

	const ready = $derived(plan !== null && plan.renaming > 0 && !busy && !problem);

	async function rename() {
		if (!ready) return;
		busy = true;
		try {
			const done = await applyRename(files, template, onClash, copy);
			open = false;
			const kept = keptSaid(done);
			if (done.job_id) {
				const renaming = plan?.renaming ?? files.length;
				const only = renaming === 1 ? plan?.rows.find(moves)?.before : undefined;
				toasts.show([
					`Renaming ${only || filesSaid(renaming)} in the background. Follow it in `,
					place('Activity', '/settings/tasks?show=now'),
					...after(kept)
				]);
			} else if (done.renamed > 0) {
				const receipt = done.receipt_id;
				const first = plan?.rows.find((row) => row.asset_id === done.first?.asset_id);
				toasts.show([...renamedSaid(done, first?.before ?? ''), ...after(kept)], {
					tone: 'success',
					action: receipt
						? { label: 'Undo', run: () => void undo(receipt, putBack(done.renamed, first?.before)) }
						: undefined
				});
			} else {
				toasts.show(kept.length > 0 ? kept : 'No files were renamed', { tone: 'error' });
			}
			ondone?.();
		} catch (failure) {
			problem = said(failure, "Sift couldn't rename the files.");
		} finally {
			busy = false;
		}
	}

	const moves = (row: RenameRow) => row.state === 'renamed' || row.state === 'numbered';

	const after = (said: ToastPiece[]) => (said.length > 0 ? [{ text: '. ' }, ...said] : []);

	const putBack = (renamed: number, before: string | undefined) =>
		renamed === 1 && before ? `Restored the name ${before}` : 'Restored every name';

	async function undo(receiptId: string, whole: string) {
		try {
			const put = await undoDecision(receiptId);
			toasts.show(undoneLine(put, whole, 'There was nothing left to undo'));
			if (put.undone) ondone?.();
		} catch (failure) {
			toasts.show(said(failure, "Sift couldn't undo that change"), { tone: 'error', failure });
		}
	}
</script>

<Modal bind:open title={heading} description={lede} sheetClass="batch-rename">
	<form
		id="batch-rename"
		onsubmit={(event) => {
			event.preventDefault();
			void rename();
		}}
	>
		{#if copies && copies.length > 1}
			<div class="copy">
				<CopiesChoice {copies} bind:value={copy} label="Which copy to rename" />
			</div>
		{/if}
		<Field
			label={one ? 'New name' : 'New names'}
			help="Click a word to add it, or type your own text."
			error={problem}
		>
			{#snippet control({ id, describedBy, invalid })}
				<!-- svelte-ignore a11y_autofocus: the sheet exists to be typed into -->
				<TextInput
					{id}
					bind:value={template}
					bind:element={box}
					{describedBy}
					{invalid}
					disabled={momentary(busy)}
					spellcheck="false"
					autocomplete="off"
					autofocus
				/>
			{/snippet}
		</Field>

		{#if words.length > 0}
			<dl class="words">
				{#each words as word (word)}
					<dt>
						<Chip size="sm" shape="square" tone="neutral" onselect={() => press(word)}>
							<span class="word">{'{' + word + '}'}</span>
						</Chip>
					</dt>
					<dd>{plan?.words[word]}</dd>
				{/each}
			</dl>
		{/if}

		<Field label="If a name already exists">
			{#snippet control({ id, describedBy })}
				<Select
					{id}
					{describedBy}
					value={onClash}
					options={ON_CLASH}
					onValueChange={(value) => (onClash = value as OnClash)}
				/>
			{/snippet}
		</Field>
	</form>

	{#if plan}
		<p class="summary" role="status">{summary(plan, onClash)}</p>
		<ol class="plan" aria-label="The new names">
			{#each plan.rows as row (row.asset_id)}
				{@const note = rowNote(row)}
				<li class="row" class:kept={!moves(row)}>
					<span class="before">{row.before || 'One file'}</span>
					<Icon name="arrow_forward" size={16} />
					<span class="after">{row.after || row.before}</span>
					<span class="note">{note ?? ''}</span>
				</li>
			{/each}
		</ol>
		{#if plan.total > plan.rows.length}
			<p class="more">
				The first {counted(plan.rows.length)} of {filesSaid(plan.total)} are shown. The rest use the same
				template.
			</p>
		{/if}
		{#if plan.as_task}
			<p class="more">
				Sift renames these files in the background, so you can keep working. You can follow the task
				in Activity.
			</p>
		{/if}
	{/if}

	{#snippet footer()}
		<div class="buttons">
			<Button type="button" onclick={() => (open = false)} disabled={momentary(busy)}>
				Cancel
			</Button>
			<Hint
				onlyWhy
				heading="Rename"
				sentence={problem ? sentenceOf(problem) : plan?.renaming === 0 ? GREYED.noNewNames : ''}
			>
				<Button
					type="submit"
					form="batch-rename"
					tone="primary"
					icon="edit_square"
					disabled={!ready}
				>
					{plan && plan.renaming > 0 ? `Rename ${filesSaid(plan.renaming)}` : 'Rename'}
				</Button>
			</Hint>
		</div>
	{/snippet}
</Modal>

<style>
	:global(.batch-rename) {
		--sheet-inline: 44rem;
	}

	.copy {
		margin-block-end: var(--space-3);
	}

	.words {
		display: grid;
		grid-template-columns: auto 1fr;
		gap: var(--space-2) var(--space-3);
		align-items: baseline;
		margin: 0 0 var(--space-4);
		margin-block-start: var(--space-2);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	dt,
	dd {
		margin: 0;
	}

	.word {
		font: var(--text-data);
	}

	.summary {
		margin: var(--space-4) 0 var(--space-2);
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.plan {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr) minmax(0, 14rem);
		gap: var(--space-1) var(--space-2);
		align-items: center;
		margin: 0;
		padding: 0;
		list-style: none;
		font: var(--text-body-sm);
	}

	.row {
		display: contents;
	}

	.before,
	.after {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.before {
		color: var(--sift-ink-3);
	}

	.after {
		color: var(--sift-ink);
	}

	.kept .after {
		color: var(--sift-ink-3);
	}

	.note {
		color: var(--sift-ink-3);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.plan {
			grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
		}

		.note {
			grid-column: 1 / -1;
		}

		.note:empty {
			display: none;
		}
	}

	.more {
		margin: var(--space-2) 0 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
