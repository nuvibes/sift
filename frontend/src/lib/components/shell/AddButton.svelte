<script lang="ts">
	/* NOT ON THE GALLERY: a singleton the layout renders, and it opens the same add sheet from every screen. */

	import { capture } from '$lib/capture/capture.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ChooseFile from '$lib/components/common/ChooseFile.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Popover from '$lib/components/common/Popover.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import SplitButton from '$lib/components/common/SplitButton.svelte';
	import { canReadClipboard } from '$lib/shell/clipboard';
	import { Destinations, FOLDERS_UNREAD } from '$lib/library/destinations.svelte';
	import { noteFolderUse, recallInterfaceState } from '$lib/shell/interface-state.svelte';
	import { carriesALink } from '$lib/components/common/drag-assign.svelte';
	import { session } from '$lib/shell/session.svelte';
	import SwapModeButton from '$lib/swap/SwapModeButton.svelte';
	import { screenBar } from './screen-bar.svelte';

	let open = $state(false);

	let url = $state('');
	let dest = $state('');

	const destinations = new Destinations();
	destinations.follow();

	function opened(isOpen: boolean) {
		if (!isOpen || !session.isAdmin) return;
		void destinations.load();
		void recallInterfaceState();
	}

	function addUrl(event: SubmitEvent) {
		event.preventDefault();
		start(url);
	}

	function pasted(event: ClipboardEvent) {
		const dropped = event.clipboardData?.getData('text') ?? '';
		if (!looksLikeALink(dropped)) return;
		event.preventDefault();
		start(dropped);
	}

	function looksLikeALink(text: string): boolean {
		try {
			const parsed = new URL(text.trim());
			return parsed.protocol === 'http:' || parsed.protocol === 'https:';
		} catch {
			return false;
		}
	}

	async function chooseFolder(folderId: string) {
		if (!folderId) return;
		noteFolderUse(folderId);
		await destinations.makeDefault(folderId);
		dest = '';
	}

	function start(link: string) {
		const trimmed = link.trim();
		if (!trimmed) return;
		void capture.submitUrl(trimmed, null);
		url = '';
		open = false;
	}

	function addFiles(files: File[]) {
		for (const file of files) void capture.submitFile(file, null);
		open = false;
	}

	const canPaste = canReadClipboard();

	const pasteHere = $derived(canPaste && session.isAdmin);

	async function pasteIn() {
		await capture.pasteFromClipboard(null);
		open = false;
	}
	let takingALink = $state(false);

	function overWithALink(event: DragEvent): void {
		if (!carriesALink(event)) return;
		event.preventDefault();
		if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
		takingALink = true;
	}

	function dropLink(event: DragEvent): void {
		takingALink = false;
		if (!carriesALink(event) || !event.dataTransfer) return;
		event.preventDefault();
		void capture.handleDrop(event.dataTransfer);
	}
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
	class="add"
	class:compact={screenBar.compact}
	class:tight={screenBar.tight}
	class:taking={takingALink}
	role="group"
	data-drop-zone="link"
	ondragenter={overWithALink}
	ondragover={overWithALink}
	ondragleave={() => (takingALink = false)}
	ondrop={dropLink}
>
	<Popover
		bind:open
		onOpenChange={opened}
		hover
		side="bottom"
		align="end"
		sideOffset={8}
		label="Add media"
		fromTheBar
	>
		{#snippet trigger({ props })}
			{#if pasteHere}
				<SplitButton
					{...props}
					data-tip="add"
					aria-label="Add"
					tone="primary"
					icon="add"
					trailingIcon="assignment_add"
					trailingLabel="Paste from clipboard"
					ontrailing={pasteIn}
				>
					Add
				</SplitButton>
			{:else}
				<Button {...props} data-tip="add" aria-label="Add" tone="primary" icon="add">Add</Button>
			{/if}
		{/snippet}

		{#if session.isAdmin}
			<form onsubmit={addUrl}>
				<Field label="Paste a link">
					{#snippet control({ id, describedBy })}
						<div class="url-row">
							<TextInput
								{id}
								{describedBy}
								type="url"
								placeholder="Paste a link"
								onpaste={pasted}
								bind:value={url}
							/>
							<Button type="submit" tone="primary" icon="add">Add</Button>
						</div>
					{/snippet}
				</Field>
			</form>

			{#if destinations.folders.length > 0}
				<Field label="Download folder">
					{#snippet control({ id, describedBy })}
						<Select
							{id}
							{describedBy}
							bind:value={dest}
							options={destinations.options}
							onValueChange={(chosen: string) => void chooseFolder(chosen)}
						/>
					{/snippet}
				</Field>
			{:else if destinations.foldersRead === 'read'}
				<p class="hint">You need a library folder before you can download. Add one first.</p>
			{:else if destinations.foldersRead === 'failed'}
				<p class="hint">{FOLDERS_UNREAD}</p>
			{/if}

			<div class="last-row">
				<ChooseFile multiple icon="upload" label="Choose files" onchooseAll={addFiles}>
					Choose files
				</ChooseFile>
				<SwapModeButton onpressed={() => (open = false)} />
			</div>
		{:else}
			<Empty scope="block">Only admins can add files.</Empty>
		{/if}
	</Popover>
</div>

<style>
	.add {
		position: relative;
	}

	.add.taking {
		border-radius: var(--radius-md);
		box-shadow: 0 0 0 var(--focus-width) var(--sift-accent);
	}

	.hint {
		margin: 0;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.url-row {
		display: flex;
		gap: var(--space-2);
	}

	.last-row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-2);
	}

	.url-row :global(.text-input) {
		flex: 1;
		min-inline-size: 0;
	}

	.add.compact :global(button.btn:has(> .label)) {
		inline-size: var(--control-height);
		padding: 0;
		justify-content: center;
	}

	.add.compact :global(button.btn > .label) {
		display: none;
	}

	.add.tight :global(.half.trail) {
		display: none;
	}

	.add.tight :global(button.btn) {
		border-radius: var(--radius-md);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.add :global(button.btn) {
			inline-size: var(--control-height);
			padding: 0;
			justify-content: center;
		}

		.add.add :global(button.btn) {
			border-radius: var(--radius-md);
		}

		.add :global(button.btn .label) {
			position: absolute;
			inline-size: var(--hairline);
			block-size: var(--hairline);
			overflow: hidden;
			clip-path: inset(50%);
			white-space: nowrap;
		}

		.add :global(.half.trail) {
			display: none;
		}

		.last-row {
			flex-direction: column;
			align-items: stretch;
		}
	}
</style>
