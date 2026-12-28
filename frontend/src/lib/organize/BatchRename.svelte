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
	/* WHY NOT BITS-UI: not a control. It is a form on the one dialog (`Modal`, which is bits-ui),
	   built from the shared field, box, chip and select. */
	/* Renaming a batch of files from one template. */
	import { Button, Chip, Field, Modal, Select, TextInput, Hint } from '$lib/components/common';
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
		/** The files, in the order they are shown, which is the order `{n}` counts in. */
		assetIds?: readonly string[];
		/** Or a folder: every file it shows, in name order. Read when the sheet opens. */
		folderId?: string | null;
		/** Told once files have new names, so whoever drew them can say so. */
		ondone?: () => void;
		/** Where the plan comes from. The server's, always, except on a page that only shows the
		 *  sheet and must write nothing. */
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

	/* One file stored in more than one folder is renamed one copy at a time: the copies that can
	   be, null until asked, so no plan is asked for before the copy is known. */
	let copies = $state<FileCopy[] | null>(null);
	let copy = $state<string | null>(null);

	/* Every open starts from the same place: a template left over from the last batch is a
	   template nobody chose for this one. */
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

	/* Which opening of the sheet is on screen: a slow answer about an earlier one is dropped. */
	let opening = 0;

	async function gather() {
		const mine = ++opening;
		let gathered: string[];
		if (folderId) {
			try {
				gathered = await folderFiles(folderId);
			} catch (failure) {
				if (mine !== opening) return;
				problem = said(failure, "The folder's files couldn't be read.");
				return;
			}
		} else gathered = assetIds.slice(0, MOST_FILES);
		if (mine !== opening) return;
		files = gathered;
		// One file starts from its own name: "{n}" would give it a " 1" nobody asked for.
		template = startingTemplate(gathered.length);
		let found: FileCopy[] = [];
		try {
			if (gathered.length === 1) found = await copiesOf(gathered[0]);
		} catch (failure) {
			if (mine === opening)
				problem = said(failure, "Sift couldn't read which folders the file is in.");
			return;
		}
		if (mine !== opening) return;
		const several = found.length > 1;
		const free = several ? found.filter((one) => one.reason === null) : [];
		// With none free, the first is still named, so its row in the plan says why.
		copy = several ? (free[0] ?? found[0]).location_id : null;
		copies = free;
	}

	/* Which plan was asked for last. The box asks on every pause in typing and the answers are
	   not bound to come back in order: only the newest question's answer may reach the screen. */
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

	/** How long the box waits after the last key before it asks. */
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
			problem = said(failure, "Sift couldn't work out the new names.");
		}
	}

	function said(failure: unknown, fallback: string): string {
		return failure instanceof ApiError && failure.detail ? failure.detail : fallback;
	}

	/** The words the server fills, in the order people reach for them. */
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

	/* The sheet's words follow the count: one file is named once its plan is read. */
	const one = $derived(files.length === 1);
	const name = $derived(one ? quoted(plan?.rows[0]?.before) : null);
	const heading = $derived(`Rename ${name ?? filesSaid(files.length)}`);
	const lede = $derived(
		one
			? `${name ?? 'The file'} gets a new name built from the words below. Only the name changes, and the file stays in its folder.`
			: 'Each file gets a name made from the words below. Only the names change, and every file stays in its folder.'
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
					`Renaming ${only || filesSaid(renaming)} as a task. Follow it in `,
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
				toasts.show(kept.length > 0 ? kept : 'No file got a new name', { tone: 'error' });
			}
			ondone?.();
		} catch (failure) {
			problem = said(failure, "The files couldn't be renamed.");
		} finally {
			busy = false;
		}
	}

	const moves = (row: RenameRow) => row.state === 'renamed' || row.state === 'numbered';

	/** A second sentence, after the first one's full stop, where there is one. */
	const after = (said: ToastPiece[]) => (said.length > 0 ? [{ text: '. ' }, ...said] : []);

	/** What Undo says when every name went back: one file by its name, several as a whole. */
	const putBack = (renamed: number, before: string | undefined) =>
		renamed === 1 && before ? `Restored the name ${before}` : 'Restored every name';

	async function undo(receiptId: string, whole: string) {
		try {
			/* Through the record's own Undo, and said from its counts: a batch where some files
			   were renamed again since goes back only in part, and says how many. */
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
			help="Press a word to insert it at the cursor, or type your own text."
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

		<Field label="When a name is taken">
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
					<!-- A file that cannot be renamed may be one this sheet was never told the name of. -->
					<span class="before">{row.before || 'One file'}</span>
					<Icon name="arrow_forward" size={16} />
					<span class="after">{row.after || row.before}</span>
					<!-- Always drawn, empty or not: the row lends four parts to four columns. -->
					<span class="note">{note ?? ''}</span>
				</li>
			{/each}
		</ol>
		{#if plan.total > plan.rows.length}
			<p class="more">
				The first {counted(plan.rows.length)} of {filesSaid(plan.total)} are shown. The rest follow the
				same rule.
			</p>
		{/if}
		{#if plan.as_task}
			<p class="more">
				Sift renames these files as a task, so you can keep working. Follow the task in Activity.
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
		/* The width only. `.sheet` clamps it to the window. */
		--sheet-inline: 44rem;
	}

	/* The copy, when there is one to choose, above the name it takes. */
	.copy {
		margin-block-end: var(--space-3);
	}

	.words {
		display: grid;
		grid-template-columns: auto 1fr;
		gap: var(--space-2) var(--space-3);
		align-items: baseline;
		margin: 0 0 var(--space-4);
		/* The words belong to the field above, so they stand off its help by the field's own gap. */
		margin-block-start: var(--space-2);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	dt,
	dd {
		margin: 0;
	}

	/* A word is data: the braces and the mono are what a reader then finds in the box. */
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

	/* Each row lends its four parts to the list's columns, so every arrow stands in one column. */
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

	/* A reason can be a sentence; it wraps in its own column rather than squeezing the names. */
	.note {
		color: var(--sift-ink-3);
	}

	/* On a phone the reason goes under its two names, which keep the whole width. */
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
