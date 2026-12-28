<script lang="ts">
	/* Adding a folder to the library: the button, and the dialog behind it. */
	import { Button, Problem, Scroller, Hint } from '$lib/components/common';
	import Modal from '$lib/components/common/Modal.svelte';
	import FolderPicker from '$lib/library/FolderPicker.svelte';
	import type { Library } from '$lib/library/library.svelte';
	import type { Picker } from '$lib/library/picker.svelte';
	import type { Grants } from '$lib/library/grants-state.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { GREYED } from '$lib/tips/greyed';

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
		refused && picker.target?.path === refused.at ? refused.said : undefined
	);

	/* What the press would add, by its name: on a phone the open folder's name is not beside it. */
	const adds = $derived(
		phoneWidth.yes && picker.target ? `Add \u201c${picker.target.name}\u201d` : 'Add folder'
	);

	/* A folder just opened is read from its first row. */
	let list = $state<HTMLElement | null>(null);
	$effect(() => {
		void picker.path;
		if (phoneWidth.yes && list) list.scrollTop = 0;
	});

	async function openAdd() {
		refused = undefined;
		// Opened fresh each time, so the dialog starts at the top of the media area rather than
		// wherever it was left after the last folder was added.
		await picker.open();
		addOpen = true;
	}

	function add(event: SubmitEvent) {
		event.preventDefault();
		// The picker stands in a pressed folder only once it has opened: until then, the one above.
		const chosen = picker.target;
		if (picker.loading || !chosen) return;
		void addPath(chosen.path, picker.scope === 'machine');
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
			// Under the picker, not in a toast that slides away.
			refused = { at: picker.target?.path, said: refusal };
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

<Modal bind:open={addOpen} title="Add a folder" sheetClass="add-sheet" scrolls={false}>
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
						explorer={(path) => void addPath(path, true)}
						labelledBy="picker-label"
						describedBy={addError ? 'picker-help picker-error' : 'picker-help'}
					/>
					<p class="help" id="picker-help">
						Press the folder whose photos and videos you want in Sift, or open a folder to choose
						one inside it. Sift imports the files and leaves them where they are.
					</p>
					{#if addError}
						<Problem id="picker-error" message={addError} />
					{/if}
				</div>

				<!--
					Only where the folder cannot be written, and only as a fact: there is no switch to
					turn on.
				-->
				{#if picker.selected && !picker.highlighted && !picker.writable}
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
				sentence={picker.target || picker.loading ? '' : GREYED.noFolder}
			>
				<Button
					type="submit"
					tone="primary"
					icon="add"
					disabled={library.busy || picker.loading || !picker.target}
				>
					<span class="adds">{adds}</span>
				</Button>
			</Hint>
		</div>
	</form>
</Modal>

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

	/* One size, whatever is inside it. */
	:global(.add-sheet) {
		display: flex;
		flex-direction: column;
		block-size: min(80vh, 42rem);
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
