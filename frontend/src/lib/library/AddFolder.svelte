<script lang="ts">
	/* Adding a folder to the library: the button, and the dialog behind it. Its last step, for a
	   library with a folder already, offers the folder's Move finished files rule before the first
	   scan starts; the step is one press to pass. */
	import {
		Button,
		MoreAbout,
		Problem,
		Scroller,
		SectionHeading,
		Hint
	} from '$lib/components/common';
	import Modal from '$lib/components/common/Modal.svelte';
	import FolderPicker from '$lib/library/FolderPicker.svelte';
	import type { Library } from '$lib/library/library.svelte';
	import { Picker } from '$lib/library/picker.svelte';
	import RuleFields from './RuleFields.svelte';
	import { MOVE_COPY, MoveRules, type Timing } from './move-rules.svelte';
	import type { Grants } from '$lib/library/grants-state.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { GREYED, momentary } from '$lib/tips/greyed';

	/* `offer` is where it stands. In Settings it is one row of a pane: the name and its sentence
	 * on the left, the button at the far edge. */
	let {
		library,
		grants,
		picker,
		offer = false
	}: {
		library: Library;
		grants: Grants;
		picker: Picker;
		offer?: boolean;
	} = $props();

	const NAME = 'Add a folder';
	const SAID =
		"Import a folder of photos and videos, and every new file that's added to the folder later.";

	let addOpen = $state(false);
	/* A refusal is about one folder: it goes when the picker stands somewhere else. */
	let refused = $state<{ at: string | undefined; said: string } | undefined>(undefined);
	const addError = $derived(
		refused && picker.selected?.path === refused.at ? refused.said : undefined
	);

	/* The last step: the folder about to be added, and where its finished files would go. Skipped for
	   the first library folder, with no other to move files to. */
	const asksForRule = $derived(library.roots.length > 0);
	const targets = new Picker();
	const rules = new MoveRules();
	let adding = $state<{ path: string; outside: boolean } | null>(null);
	let timing = $state<Timing>('finished');
	let checked = $state(true);
	let ruleError = $state<string | null>(null);
	/* Added and not read yet, while its rule is refused: read however the sheet is left. */
	let unread = $state<string | null>(null);
	/* The folder the rule was last tried with, from the list or from Explorer. */
	let asked = '';
	const busy = $derived(library.busy || rules.busy);

	/* What the press would add, by its name: on a phone the open folder's name is not beside it. */
	const adds = $derived(
		asksForRule
			? MOVE_COPY.next
			: phoneWidth.yes && picker.selected
				? `Add \u201c${picker.selected.name}\u201d`
				: 'Add folder'
	);

	/* A folder just opened is read from its first row. */
	let list = $state<HTMLElement | null>(null);
	$effect(() => {
		void picker.path;
		if (phoneWidth.yes && list) list.scrollTop = 0;
	});

	async function openAdd() {
		refused = undefined;
		adding = null;
		// Opened fresh each time, on the folders in Sift, never on the drives it was left on.
		picker.scope = 'granted';
		await picker.openForSheet();
		addOpen = true;
	}

	function add(event: SubmitEvent) {
		event.preventDefault();
		// The picker stands in a pressed folder only once it has opened: until then, the one above.
		const chosen = picker.selected;
		if (picker.loading || !chosen) return;
		void chose(chosen.path, picker.scope === 'machine');
	}

	async function chose(path: string, outside: boolean) {
		if (!asksForRule) return void (await addPath(path, outside));
		refused = undefined;
		timing = 'finished';
		checked = true;
		ruleError = null;
		rules.targetOutside = false;
		await targets.openForSheet();
		adding = { path, outside };
	}

	/* The folder is in the library before its rule is set, and read only once the rule is. */
	async function addWithRule(set: 'put' | 'addTargetAndPut', target = targets.selected?.path) {
		if (!adding || !target || busy) return;
		asked = target;
		const { path, outside } = adding;
		if (unread === null) {
			if (outside) await grants.ensure(path);
			const made = await library.addRootUnread(path);
			if ('refusal' in made) return refuse(made.refusal);
			unread = made.id;
		}
		ruleError = await rules[set](path, target, timing, checked);
		if (ruleError === null) await finish();
	}

	/** Read what was added and close: with its rule, or without one. */
	async function finish() {
		const path = adding?.path;
		const id = unread;
		if (!path) return;
		if (id === null) return void (await addPath(path, adding!.outside));
		unread = null;
		addOpen = false;
		await library.readRoot(id, path);
		await picker.open();
	}

	/* Under the picker the folder was chosen in, not in a toast that slides away. */
	function refuse(said: string) {
		adding = null;
		refused = { at: picker.selected?.path, said };
	}

	function backToFolder() {
		if (unread === null && !busy) adding = null;
	}

	async function addPath(path: string, outside: boolean) {
		refused = undefined;
		/* A folder picked off the machine or in its dialog has never been handed over, so it is
		   handed over here, silently, because the grant and the add read as one job to the person
		   doing them, and `ensure` says nothing when the folder was already granted or sits inside
		   one that was. */
		if (outside) await grants.ensure(path);

		const refusal = await library.addRoot(path);
		if (refusal) {
			refuse(refusal);
			return;
		}
		addOpen = false;
		// Back to the top.
		await picker.open();
	}
</script>

{#snippet press()}
	<Button tone="secondary" icon="add" onclick={() => void openAdd()}>Add a folder</Button>
{/snippet}

{#if offer}
	<div class="offer">
		<p class="offer-name">{NAME}</p>
		<p class="offer-said">{SAID}</p>
		{@render press()}
	</div>
{:else}
	<LabelledRow id="library.add" label={NAME} help={SAID}>
		{@render press()}
	</LabelledRow>
{/if}

<Modal
	bind:open={addOpen}
	title={NAME}
	sheetClass="add-sheet"
	scrolls={false}
	held={adding !== null && busy}
	onback={adding && unread === null ? backToFolder : undefined}
	onOpenChange={(open) => {
		if (!open && unread !== null) void finish();
	}}
>
	{#if adding}
		{@render ruleStep(adding.path)}
	{:else}
		{@render folderStep()}
	{/if}
</Modal>

<!-- The rule's own second step (`MoveRules`), its details drawn once a folder is chosen. -->
{#snippet ruleStep(path: string)}
	<div class="add rule-step">
		<Scroller viewportClass="rule-scroll">
			<div class="add-body">
				<div class="field">
					<SectionHeading level={3}>{MOVE_COPY.heading}</SectionHeading>
					<p class="help" id="move-rule-help">{MOVE_COPY.help}</p>
					<p class="from">{MOVE_COPY.from} <bdi>{path}</bdi></p>
				</div>
				<div class="field">
					<span class="to" id="add-rule-to">{MOVE_COPY.to}</span>
					<FolderPicker
						picker={targets}
						labelledBy="add-rule-to"
						describedBy="move-rule-help"
						explorer={(target) => void addWithRule('put', target)}
					/>
				</div>
				{#if targets.selected}
					<RuleFields bind:timing bind:checked />
				{:else}
					<MoreAbout text={`${MOVE_COPY.held} ${MOVE_COPY.kept}`} />
				{/if}
				{#if ruleError}
					<Problem message={ruleError} />
				{/if}
			</div>
		</Scroller>

		<div class="dialog-actions rule-actions">
			{#if unread === null}
				<span class="step-back">
					<Button tone="quiet" disabled={momentary(busy)} onclick={backToFolder}>
						{MOVE_COPY.back}
					</Button>
				</span>
			{/if}
			<Button tone="secondary" disabled={momentary(busy)} onclick={() => void finish()}>
				{MOVE_COPY.addWithout}
			</Button>
			{#if rules.targetOutside}
				<Button
					tone="secondary"
					icon="create_new_folder"
					disabled={momentary(busy)}
					onclick={() => void addWithRule('addTargetAndPut', asked)}
				>
					{MOVE_COPY.addTarget}
				</Button>
			{/if}
			<Hint
				onlyWhy
				heading={MOVE_COPY.addWith}
				sentence={targets.selected || targets.loading ? '' : GREYED.noFolder}
			>
				<Button
					tone="primary"
					icon="add"
					{busy}
					disabled={busy || targets.loading || !targets.selected}
					onclick={() => void addWithRule('put')}
				>
					{MOVE_COPY.addWith}
				</Button>
			</Hint>
		</div>
	</div>
{/snippet}

{#snippet folderStep()}
	<!--
		The picker IS the dialog, rather than a box inside a form: the thing you came here to do (point
		at a folder) is the largest part of the screen, not the smallest part under a name field and
		two paragraphs.
	-->
	<form onsubmit={add} class="add">
		<Scroller viewportClass="add-scroll" onviewport={(element) => (list = element)}>
			<div class="add-body">
				<div class="field">
					<FolderPicker
						{picker}
						device
						imports
						whole
						explorer={(path) => void chose(path, true)}
						labelledBy="picker-label"
						describedBy={addError ? 'picker-help picker-error' : 'picker-help'}
					/>
					<p class="help" id="picker-help">
						Press folders until you're in the one whose photos and videos you want in Sift. Sift
						imports the files and leaves them where they are.
					</p>
					{#if addError}
						<Problem id="picker-error" message={addError} />
					{/if}
				</div>

				<!--
					Only where the folder cannot be written, and only as a fact: there is no switch to
					turn on.
				-->
				{#if picker.selected && !picker.writable}
					<p class="quiet">
						{picker.readOnlyMount
							? "This folder is read-only for Sift. Sift can show everything in the folder, but can't delete, rename or move anything there."
							: "Sift isn't allowed to write in this folder, so Sift can show everything in the folder but can't delete, rename or move anything there."}
					</p>
				{/if}
			</div>
		</Scroller>

		<div class="dialog-actions">
			<Button onclick={() => (addOpen = false)}>Cancel</Button>
			<Hint
				onlyWhy
				heading={adds}
				sentence={picker.selected || picker.loading ? '' : GREYED.noFolder}
			>
				<Button
					type="submit"
					tone="primary"
					icon={asksForRule ? undefined : 'add'}
					disabled={library.busy || picker.loading || !picker.selected}
				>
					<span class="adds">{adds}</span>
				</Button>
			</Hint>
		</div>
	</form>
{/snippet}

<style>
	/* The wall's act: one column, centred under the sentence above it, the way `Empty` stacks
	   its own glyph and sentence. */
	.offer {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: var(--space-1);
		text-align: center;
	}

	.offer-name {
		margin: 0;
		font: var(--text-label);
		color: var(--sift-ink);
	}

	.offer-said {
		margin: 0 0 var(--space-2);
		max-inline-size: 46ch;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	/* One size, whatever is inside it: tall enough for the rule's step whole, where the window is. */
	:global(.add-sheet) {
		display: flex;
		flex-direction: column;
		block-size: min(80vh, 56rem);
	}

	.add {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		margin-block-start: var(--space-5);
		padding: var(--space-5);
		/* The card's light, its edge under this transparent border (see `--sift-card`). */
		background: var(--sift-card);
		border: 1px solid transparent;
		border-radius: var(--radius-lg);
		max-inline-size: var(--reading-measure);
		flex: 1;
		min-block-size: 0;
	}

	/* The same four parts a Field draws, for a widget a Field cannot label. */
	.field {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.to {
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	.from {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
		overflow-wrap: anywhere;
	}

	/* The way back on a line of its own, so the two answers stand side by side. */
	.rule-actions {
		flex-wrap: wrap;
	}

	.step-back {
		flex-basis: 100%;
	}

	/* What stands at the end of a line is clear of the scrollbar. */
	.rule-step :global(.rule-scroll) {
		padding-inline-end: var(--space-3);
	}

	.field .help {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	/* The buttons stay put; only what is above them scrolls. */
	.add-body {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	/* The region takes the flexible height. It is the thing that scrolls, so it is the thing
	   that has to be told how much room it has. */
	.add :global(.scroll-root) {
		flex: 1;
		min-block-size: 0;
	}

	/* The picker's own list height is declared ONCE, by the picker itself: `.picker
	   :global(.scroll-root)` in `FolderPicker.svelte`. */

	/* On a phone the sheet is the screen's height and the list its width, with no card between. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		:global(.add-sheet) {
			block-size: 100%;
		}

		/* The words at the end of a line stand clear of the scrollbar. */
		:global(.add-scroll) {
			padding-inline-end: var(--space-3);
		}

		.add {
			margin-block-start: 0;
			padding: 0;
			border: 0;
			background: none;
			max-inline-size: none;
		}

		/* A long name is cut in the press rather than pushing Cancel off the line. */
		.adds {
			display: block;
			max-inline-size: 50vw;
			overflow: hidden;
			white-space: nowrap;
			text-overflow: ellipsis;
		}
	}

	/* The row of answers at the foot of the add dialog: apart from the scrolling body above
	   them, and against the far end so the primary is where it is in every other sheet, not two
	   buttons hard against the left edge under an unseparated body. */
	.dialog-actions {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-2);
		padding-block-start: var(--space-3);
		border-block-start: 1px solid var(--sift-line);
	}
</style>
