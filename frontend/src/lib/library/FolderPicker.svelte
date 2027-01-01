<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import Button from '$lib/components/common/Button.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import { bridge } from '$lib/bridge';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { tick } from 'svelte';
	import { NO_FOLDERS_YET, PICK_A_FOLDER, type Picker } from './picker.svelte';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		picker: Picker;
		labelledBy: string;
		describedBy?: string;
		selectable?: boolean;
		device?: boolean;
		explorer?: (path: string) => void;
		imports?: boolean;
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

	const listName = $derived(
		!picker.atTopLevel
			? picker.names.length > 0
				? 'Which file'
				: 'Which folder'
			: picker.scope === 'machine'
				? 'Drives on the computer running Sift'
				: 'Folders already in Sift'
	);

	const waited = $derived(
		!picker.loading || picker.late === 'no'
			? null
			: picker.late === 'reading'
				? 'Loading folders\u2026'
				: 'Still loading folders. This can take longer if a drive is asleep.'
	);

	let trail = $state<HTMLElement | null>(null);
	$effect(() => {
		void picker.breadcrumb;
		if (trail) trail.scrollLeft = trail.scrollWidth;
	});

	let list = $state<HTMLElement | null>(null);

	let wentIn = false;
	function secondClick(event: MouseEvent): boolean {
		if (event.detail <= 1) wentIn = false;
		return wentIn;
	}

	async function go(event: MouseEvent, move: () => Promise<void>, inside = false) {
		if (secondClick(event)) return;
		wentIn = inside;
		const pressed = event.currentTarget as HTMLElement;
		list?.focus({ preventScroll: true });
		await move();
		await tick();
		if (document.activeElement !== list) return;
		const row = pressed.isConnected ? pressed : list?.querySelector<HTMLElement>('.entry');
		row?.focus();
	}

	async function explore() {
		const chosen = await bridge.chooseFolder();
		if (chosen !== null) explorer?.(chosen);
	}
</script>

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

	{#if !picker.loading && picker.atTopLevel && picker.names.length === 0 && picker.entries.length > 0}
		<p class="quiet note" role="status">{PICK_A_FOLDER}</p>
	{/if}

	{#if !picker.loading && !picker.nothingGranted && !picker.atTopLevel}
		{#if picker.names.length > 0}
			{#if picker.files.length === 0}
				<p class="quiet note">
					This folder doesn't contain a file you can choose. Open another folder.
				</p>
			{/if}
		{:else if picker.fileCount > 0}
			<p class="quiet note">
				{picker.fileCount === 1 ? '1 file' : `${counted(picker.fileCount)} files`} in this folder. {picker
					.entries.length === 0 && imports
					? 'Choose this folder to import its files.'
					: ''}
			</p>
		{:else if picker.entries.length === 0}
			<p class="quiet note">
				This folder is empty. You can still choose it{imports
					? ', and Sift imports any files you add to it later'
					: ''}.
			</p>
		{/if}
	{/if}
</div>

<style>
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

	nav :global(.crumb[aria-current='true']) {
		color: var(--sift-ink);
		font-weight: 600;
	}

	.entries {
		list-style: none;
		margin: 0;
		padding: 0;
	}

	.entries:empty::after {
		content: '';
		display: block;
	}

	.row {
		display: flex;
		align-items: center;
	}

	.tick {
		display: inline-flex;
		flex: none;
		margin-inline: var(--space-3) 0;
	}

	.entries :global(.entry) {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		flex: 1;
		min-width: 0;
		height: var(--space-8);
		padding: 0 var(--space-3);
		color: var(--sift-ink);
		font: inherit;
		text-align: left;
	}

	.entries :global(.up) {
		width: 100%;
	}

	.entries :global(.entry .name) {
		flex: 1;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.entries :global(.entry:not(.up) > .icon:first-child) {
		color: var(--sift-folder);
	}

	.entries :global(.up) {
		color: var(--sift-ink-3);
	}

	.entries :global(.entry.file) {
		color: var(--sift-ink-2);
	}

	.glyph {
		display: inline-flex;
		color: var(--sift-ink-3);
	}

	.note {
		padding: var(--space-3);
	}

	.waited {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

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
