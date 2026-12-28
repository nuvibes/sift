<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import { Button, Checkbox, Pressable, Problem, Spinner } from '$lib/components/common';
	import { bridge } from '$lib/bridge';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { tick } from 'svelte';
	import { NO_FOLDERS_YET, PICK_A_FOLDER, type Picker } from './picker.svelte';
	import { momentary } from '$lib/tips/greyed';

	/* Choosing a folder, or a file in one. One press on a folder goes inside it, and the folder the
	 * list stands in is the one taken. A breadcrumb over a list, rather than a tree that opens in
	 * place. Every chooser of a place on the server is this one. */

	interface Props {
		picker: Picker;
		/** The id of the element naming this picker. A list of folders is not a form control, so it
		 * is named the way a widget is rather than by a `label for=`. */
		labelledBy: string;
		/** The ids of the help and error text belonging to it, space separated. */
		describedBy?: string;
		/** Whether each folder gets a tick to add it to a set. */
		selectable?: boolean;
		/** Whether the rest of this device can be walked too, beside the folders Sift has; the
		 * list's name is then drawn here, with the press between the two. */
		device?: boolean;
		/** Given a folder chosen in this computer's own folder dialog; offered only in the app, on the
		 * computer running Sift. */
		explorer?: (path: string) => void;
		/** Whether the folder chosen is added to the library, so its files are imported. */
		imports?: boolean;
		/** On a phone the list is its caller's whole width and height, scrolled by the caller. */
		whole?: boolean;
	}

	let {
		picker,
		labelledBy,
		describedBy,
		selectable = false,
		device = false,
		explorer,
		imports = false,
		whole = false
	}: Props = $props();

	const canExplore = $derived(
		explorer !== undefined && picker.names.length === 0 && bridge.canChooseFolder()
	);

	/* What the list is: the folders Sift has at the top, the drives at the top of the computer,
	   and otherwise the question the list answers. */
	const listName = $derived(
		!picker.atTopLevel
			? picker.names.length > 0
				? 'Which file'
				: 'Which folder'
			: picker.scope === 'machine'
				? 'Drives on the computer running Sift'
				: 'Folders already in Sift'
	);

	/* Said only once the wait is long enough to notice (`Picker.late`). */
	const waited = $derived(
		!picker.loading || picker.late === 'no'
			? null
			: picker.late === 'reading'
				? 'Reading the folders\u2026'
				: 'Still reading the folders. A drive that was asleep can take a while to answer.'
	);

	/* A phone's trail is one line: it stands at its end, where the open folder is. */
	let trail = $state<HTMLElement | null>(null);
	$effect(() => {
		void picker.breadcrumb;
		if (trail) trail.scrollLeft = trail.scrollWidth;
	});

	let list = $state<HTMLElement | null>(null);

	/* A double click is one press on the folder it began on: its second click lands on whatever the
	   new list has put under the pointer. */
	let wentIn = false;
	function secondClick(event: MouseEvent): boolean {
		if (event.detail <= 1) wentIn = false;
		return wentIn;
	}

	/* Moves to another folder and keeps the keyboard in the list. The list itself holds the focus
	   while the folder opens: the row pressed leaves with the folder it was in, and a sheet whose
	   focused row goes sends the focus to its first press. */
	async function go(event: MouseEvent, move: () => Promise<void>, inside = false) {
		if (secondClick(event)) return;
		wentIn = inside;
		const pressed = event.currentTarget as HTMLElement;
		list?.focus({ preventScroll: true });
		await move();
		await tick();
		// Moved on by the person while the folder was opening.
		if (document.activeElement !== list) return;
		const row = pressed.isConnected ? pressed : list?.querySelector<HTMLElement>('.entry');
		row?.focus();
	}

	async function explore() {
		const chosen = await bridge.chooseFolder();
		// Closing the dialog without choosing changes nothing.
		if (chosen !== null) explorer?.(chosen);
	}
</script>

<!-- What the list is, with the way to the other list beside it; a caller without the device
     names the list itself. -->
{#snippet explorerPress()}
	<Button tone="quiet" onclick={() => void explore()}>Choose in Explorer&hellip;</Button>
{/snippet}

{#if device}
	<div class="list-head">
		<span class="label" id={labelledBy}>{listName}</span>
		<span class="head-presses">
			{#if canExplore}{@render explorerPress()}{/if}
			{#if picker.scope === 'granted'}
				<Button tone="quiet" onclick={() => void picker.look('machine')}>
					Browse the computer running Sift
				</Button>
			{:else}
				<Button tone="quiet" onclick={() => void picker.look('granted')}>
					Back to the folders in Sift
				</Button>
			{/if}
		</span>
	</div>
{:else if canExplore}
	<div class="list-head end">{@render explorerPress()}</div>
{/if}

{#snippet steps()}
	{#each picker.breadcrumb as crumb, index (crumb.path)}
		{#if index > 0}
			<Icon name="chevron_right" />
		{/if}
		<Button
			tone="ghost"
			class="crumb"
			aria-current={index === picker.breadcrumb.length - 1 ? 'true' : undefined}
			disabled={momentary(picker.loading)}
			onclick={(event) => void go(event, () => picker.open(crumb.path))}
		>
			{crumb.name}
		</Button>
	{/each}
{/snippet}

<div class="picker" class:whole>
	<!-- Only inside a folder: over the list of folders Sift already has there is no place to name,
	     and the heading above the picker already says what the list is. -->
	{#if !picker.atTopLevel}
		<nav class="crumbs" aria-label="Folder location">
			{#if phoneWidth.yes}
				<Scroller horizontal visibility="scroll" onviewport={(element) => (trail = element)}>
					<div class="one-line-trail">{@render steps()}</div>
				</Scroller>
			{:else}
				{@render steps()}
			{/if}
		</nav>
	{/if}

	<Problem message={picker.failed} />

	<div class="viewport">
		<Scroller>
			<ul
				class="entries"
				bind:this={list}
				tabindex="-1"
				aria-labelledby={labelledBy}
				aria-describedby={describedBy}
				aria-busy={picker.loading}
			>
				{#if picker.canGoUp}
					<li>
						<Pressable
							class="entry up"
							feedback="wash"
							radius="sm"
							disabled={momentary(picker.loading)}
							onclick={(event) => void go(event, () => picker.up())}
						>
							<Icon name="arrow_back" />
							<span>Back</span>
						</Pressable>
					</li>
				{/if}

				{#each picker.entries as entry (entry.path)}
					<li class="row">
						<!-- Tick to add the folder; press the name to go inside it. -->
						{#if selectable}
							<span class="tick">
								<Checkbox
									state={picker.isChosen(entry.path) ? 'on' : 'off'}
									disabled={momentary(picker.loading)}
									onchange={() => picker.choose(entry)}
									label="Add {entry.name}"
								/>
							</span>
						{/if}
						<Pressable
							class="entry"
							feedback="wash"
							radius="sm"
							disabled={momentary(picker.loading)}
							onclick={(event) => void go(event, () => picker.open(entry.path), true)}
						>
							<Icon name="folder" filled />
							<span class="name">{entry.name}</span>
							<span class="glyph"><Icon name="chevron_right" /></span>
						</Pressable>
					</li>
				{/each}

				<!-- In a chooser of a file, the files it offers here, after the folders. -->
				{#each picker.files as entry (entry.path)}
					<li class="row">
						<Pressable
							class="entry file"
							feedback="wash"
							radius="sm"
							picked={picker.file?.path === entry.path}
							disabled={momentary(picker.loading)}
							onclick={(event) => {
								if (!secondClick(event)) picker.pick(entry);
							}}
						>
							<!-- Wrapped, so the folder's yellow stays the folders'. -->
							<span class="glyph"><Icon name="article" /></span>
							<span class="name">{entry.name}</span>
							{#if picker.file?.path === entry.path}
								<Icon name="check" />
							{/if}
						</Pressable>
					</li>
				{/each}
			</ul>
		</Scroller>
	</div>

	{#if waited}
		<p class="quiet note waited" role="status"><Spinner size={16} />{waited}</p>
	{/if}

	{#if device && !picker.loading && picker.nothingGranted && picker.scope === 'granted'}
		<p class="quiet note" role="status">{NO_FOLDERS_YET}</p>
	{/if}

	<!-- What a grey press beside the list waits for. -->
	{#if !picker.loading && picker.atTopLevel && picker.names.length === 0 && picker.entries.length > 0}
		<p class="quiet note" role="status">{PICK_A_FOLDER}</p>
	{/if}

	<!-- What is in here that the list above does not show. -->
	{#if !picker.loading && !picker.nothingGranted && !picker.atTopLevel}
		{#if picker.names.length > 0}
			{#if picker.files.length === 0}
				<p class="quiet note">
					There's no file here you can choose. Open the folder that holds the file.
				</p>
			{/if}
		{:else if picker.fileCount > 0}
			<p class="quiet note">
				{picker.fileCount === 1 ? '1 file' : `${counted(picker.fileCount)} files`} in this folder. {picker
					.entries.length === 0 && imports
					? 'Choose this folder and Sift imports the files.'
					: ''}
			</p>
		{:else if picker.entries.length === 0}
			<p class="quiet note">
				This folder is empty. You can still choose this folder{imports
					? ', and Sift imports anything you put in it later'
					: ''}.
			</p>
		{/if}
	{/if}
</div>

<style>
	/* The list's name on the left and the way to the other list at the right edge, on one line. */
	.list-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
	}

	.list-head.end {
		justify-content: flex-end;
	}

	.head-presses {
		display: flex;
		gap: var(--space-2);
	}

	.list-head .label {
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	.picker {
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-md);
		background: var(--sift-surface-2);
		overflow: hidden;
	}

	.crumbs {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-1);
		padding: var(--space-2) var(--space-3);
		border-bottom: 1px solid var(--sift-line);
		background: var(--sift-surface-3);
		color: var(--sift-ink-3);
	}

	/* The one you are in reads as the one you are in. */
	nav :global(.crumb[aria-current='true']) {
		color: var(--sift-ink);
		font-weight: 600;
	}

	/* A FIXED height, not a maximum. */
	.entries {
		list-style: none;
		margin: 0;
		padding: 0;
		/* Focused only between two folders, never a stop of its own. */
		outline: none;
	}

	/* An empty folder still has to hold the space open, or the one case with nothing in it puts
	   the jump straight back. */
	.entries:empty::after {
		content: '';
		display: block;
	}

	.row {
		display: flex;
		align-items: center;
	}

	/* Only where the box sits in the row. The box itself (its size, its edge, its tick) is
	   `Checkbox`'s. */
	.tick {
		display: inline-flex;
		flex: none;
		margin-inline: var(--space-3) 0;
	}

	/* A folder row: a whole surface that is pressed, so `Pressable`. */
	.entries :global(.entry) {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		/* Fills the row beside the tick; `min-width: 0` lets a long name ellipsis rather than
		   push the row wider than the picker. */
		flex: 1;
		min-width: 0;
		height: var(--space-8);
		padding: 0 var(--space-3);
		color: var(--sift-ink);
		font: inherit;
		text-align: left;
	}

	/* The Back row has no tick, so it spans the whole width on its own. */
	.entries :global(.up) {
		width: 100%;
	}

	.entries :global(.entry .name) {
		flex: 1;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	/* The folder glyph in a warm Explorer-style folder yellow, so the list reads at a glance as
	   a file browser rather than a wall of one-colour rows. */
	.entries :global(.entry:not(.up) > .icon:first-child) {
		color: var(--sift-folder);
	}

	.entries :global(.up) {
		color: var(--sift-ink-3);
	}

	/* A file offered beside the folders: its own glyph, in the quieter ink, and no way inside. */
	.entries :global(.entry.file) {
		color: var(--sift-ink-2);
	}

	.glyph {
		display: inline-flex;
		color: var(--sift-ink-3);
	}

	/* The note under the list. Only the INSET is this picker's (the ink, the face and the margin
	   are the `.quiet` utility's), so the sentence lines up with the folder rows above it. */
	.note {
		padding: var(--space-3);
	}

	.waited {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	/* The cap moves onto the box that SCROLLS, and the rule is `:global` because that box is
	 * rendered by the shared region rather than written here. */
	.viewport :global(.scroll-root) {
		max-block-size: 15rem;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.crumbs {
			display: block;
			padding-block: 0;
		}

		.one-line-trail {
			display: flex;
			align-items: center;
			gap: var(--space-1);
			inline-size: max-content;
		}

		.entries :global(.entry) {
			height: var(--touch-target);
		}

		.list-head {
			flex-wrap: wrap;
			row-gap: 0;
		}

		/* No box round it and no scrolling of its own; the trail stays in view over the list. */
		.picker.whole {
			overflow: visible;
			border-inline: 0;
			border-radius: 0;
			background: none;
		}

		.whole .crumbs {
			position: sticky;
			z-index: 1;
			inset-block-start: 0;
		}

		.whole .viewport :global(.scroll-root) {
			max-block-size: none;
		}
	}
</style>
